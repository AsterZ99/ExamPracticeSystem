"""P4 审计运行与候选暂存在**真 PostgreSQL** 上的闭环（第七轮审计 §4.3）。

为什么这些用例不能放 SQLite 车道：

- Q75 的 `risk_flags` 统计：SQLite 的 `json` 列没有"无相等运算符"问题，
  只有在 PostgreSQL 上跑过才知道统计路径可用；
- Q77 的稀疏 ID 计数与 Q78 的唯一索引竞态：唯一约束、事务与 SAVEPOINT
  语义只有真库才算数 —— SQLite 连"并发插入撞唯一索引"都复现不出来；
- 迁移 `037`/`038` 建出的约束与默认值在真库上的实际形状。

闭环走 `_handle_payload`（鉴权 → 协议分类 → scope → service 的完整请求体
路径；真实 socket 已由 `scripts/mcp_agent_live_test.py` 的 uvicorn 实测覆盖）：
start → 分页 → search/read → validate → 混合批次 submit → status → finish → 重放。

默认**跳过**；设置 `AI_TEST_DATABASE_URL` 后执行（AC-AI-03 的守卫先跑）。
"""

from __future__ import annotations

import itertools
import json
import os
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api import mcp as mcp_module
from app.models.ai_audit import AiAuditRun, AiProposalBatch
from app.models.question import Question
from app.services import ai_audit, ai_mcp_tokens
from app.services.ai_audit import ToolInputError, base_question_hash

from .guard import AI_TEST_DATABASE_URL_ENV
from .test_ai_mcp_live import ADMIN_ID, BANK, McpLiveBase

SKIP_REASON = (
    f"设置 {AI_TEST_DATABASE_URL_ENV}（bash scripts/ai_test_env.sh url 的输出）后才会跑真库用例"
)

QUESTION_IDS = (93001, 93005)  # 稀疏：2~4 缺位，验证 Q77 的计数口径
OTHER_BANK = 9102
OTHER_BANK_QUESTION_ID = 93999


@unittest.skipUnless(os.getenv(AI_TEST_DATABASE_URL_ENV), SKIP_REASON)
class AuditClosureLiveTests(McpLiveBase):
    def _clean(self) -> None:
        """先清本类用到的 P4 暂存链（只清本题库两个 bank 的 run），
        再走基类的 MCP/题目/资料清理 —— questions 对 ai_proposal_items
        是 RESTRICT，顺序反了会让清理自己撞外键。"""

        with self.engine.begin() as connection:
            for statement in (
                "DELETE FROM ai_proposal_citations WHERE item_id IN ("
                " SELECT i.id FROM ai_proposal_items i"
                " JOIN ai_audit_runs r ON r.id = i.run_id"
                " WHERE r.bank_id IN (:a, :b))",
                "DELETE FROM ai_proposal_items WHERE run_id IN ("
                " SELECT id FROM ai_audit_runs WHERE bank_id IN (:a, :b))",
                "DELETE FROM ai_proposal_batches WHERE run_id IN ("
                " SELECT id FROM ai_audit_runs WHERE bank_id IN (:a, :b))",
                "DELETE FROM ai_audit_runs WHERE bank_id IN (:a, :b)",
            ):
                connection.execute(text(statement), {"a": BANK, "b": OTHER_BANK})
        super()._clean()

    def _seed_p4_bank(self, db: Session) -> None:
        """题库 BANK：稀疏题目 + ready 资料（版本 92011，chunk 92051）。"""

        self._ensure_owner(db)
        from app.models.bank_source_version import BankSourceVersion
        from app.models.source_chunk import SourceChunk
        from app.models.source_document import SourceDocument, SourceDocumentVersion
        from app.models.question_bank import QuestionBank

        db.add(QuestionBank(id=BANK, name="P4 真库闭环题库", sort_order=0, is_default=False))
        db.flush()
        for qid in QUESTION_IDS:
            db.add(
                Question(
                    id=qid, bank_id=BANK, type="single", content=f"题干 {qid}",
                    options={"A": "a", "B": "b"}, answer="A",
                )
            )
        db.add(QuestionBank(id=OTHER_BANK, name="P4 真库另一库", sort_order=1, is_default=False))
        db.flush()
        db.add(
            Question(
                id=OTHER_BANK_QUESTION_ID, bank_id=OTHER_BANK, type="single",
                content="别库的题", options={"A": "x"}, answer="A",
            )
        )
        db.add(SourceDocument(id=92001, title="P4 真库资料"))
        db.flush()
        db.add(
            SourceDocumentVersion(
                id=92011, document_id=92001, version_number=1,
                original_filename="p4.pdf", storage_key="kp4", sha256="hp4",
                mime_type="application/pdf", byte_size=1, status="ready",
            )
        )
        db.flush()
        db.add(
            BankSourceVersion(bank_id=BANK, source_version_id=92011,
                              is_active=True, priority=0)
        )
        db.add(
            SourceChunk(
                id=92051, source_version_id=92011, ordinal=0,
                content="真库上的原文块：牛顿第二定律。", content_hash="c92051",
                locator={"page": 1}, char_count=15,
            )
        )
        db.commit()

    def _token(self, db: Session) -> tuple[str, int]:
        plaintext, row = ai_mcp_tokens.create_token(
            db, owner_admin_id=ADMIN_ID, scope="proposals:write", expires_at=None
        )
        return plaintext, int(row.id)

    def _rpc(
        self, db: Session, token: str, name: str, arguments: dict, ids: itertools.count
    ) -> dict:
        """走完整请求体路径（鉴权/协议/scope/审计都过一遍），返回结构化载荷。"""

        body = {
            "jsonrpc": "2.0",
            "id": next(ids),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        response = mcp_module._handle_payload(db, token, json.dumps(body).encode())
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.body)["result"]
        return payload["structuredContent"]

    def _start(self, db: Session, token_id: int) -> int:
        return int(ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"])

    def _item_count(self, run_id: int) -> int:
        with self.engine.begin() as connection:
            return int(
                connection.execute(
                    text("SELECT count(*) FROM ai_proposal_items WHERE run_id = :r"),
                    {"r": run_id},
                ).scalar_one()
            )

    # -------------------------------------------------------------- 闭环

    def test_full_p4_closure_on_postgres(self) -> None:
        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token, token_id = self._token(db)
            ids = itertools.count(1)

            start = self._rpc(
                db, token, "start_bank_audit",
                {"bank_id": BANK, "resume_key": "closure-live"}, ids,
            )
            run_id = start["run_id"]
            self.assertEqual(start["max_question_id"], max(QUESTION_IDS))
            self.assertEqual(start["source_version_ids"], [92011])

            page1 = self._rpc(
                db, token, "get_audit_page",
                {"run_id": run_id, "cursor": 0, "limit": 1}, ids,
            )
            self.assertEqual(
                [i["question_id"] for i in page1["items"]], [QUESTION_IDS[0]]
            )
            page2 = self._rpc(
                db, token, "get_audit_page",
                {"run_id": run_id, "cursor": page1["next_cursor"]}, ids,
            )
            self.assertEqual(
                [i["question_id"] for i in page2["items"]], [QUESTION_IDS[1]]
            )
            # Q82：确认 page2（交付未确认前进度不计入），空页收尾。
            page3 = self._rpc(
                db, token, "get_audit_page",
                {"run_id": run_id, "cursor": page2["next_cursor"]}, ids,
            )
            self.assertEqual(page3["items"], [])
            self.assertEqual(page3["confirmed_cursor"], 93005)

            search = self._rpc(
                db, token, "search_bank_sources",
                {"run_id": run_id, "query": "牛顿", "mode": "keyword"}, ids,
            )
            self.assertEqual(search["results"][0]["chunk_id"], 92051)
            read = self._rpc(
                db, token, "read_source_chunks",
                {"run_id": run_id, "chunk_ids": [92051]}, ids,
            )
            self.assertEqual(read["out_of_scope_chunk_ids"], [])

            question = db.get(Question, QUESTION_IDS[0])
            good = {
                "idempotency_key": "live-good", "question_id": QUESTION_IDS[0],
                "kind": "format_fix",
                "candidate": {
                    "base_question_hash": base_question_hash(question),
                    # Q116：无引用候选只能做纯排版变换（追加句末标点）。
                    "after": {"content": question.content + "。"},
                },
                "citations": [],
            }
            bad = {
                "idempotency_key": "live-bad", "question_id": OTHER_BANK_QUESTION_ID,
                "kind": "format_fix",
                "candidate": {
                    "base_question_hash": base_question_hash(question),
                    "after": {"content": "x"},
                },
                "citations": [],
            }
            validate_bad = self._rpc(
                db, token, "validate_question_candidate",
                {
                    "run_id": run_id, "question_id": QUESTION_IDS[1],
                    "kind": "format_fix",
                    "candidate": {
                        "base_question_hash": base_question_hash(
                            db.get(Question, QUESTION_IDS[1])
                        ),
                        "after": {"content": ""},
                    },
                    "citations": [],
                },
                ids,
            )
            self.assertFalse(validate_bad["can_submit"])
            self.assertIn(
                "AFTER_RULE_VIOLATION", {e["code"] for e in validate_bad["errors"]}
            )

            submitted = self._rpc(
                db, token, "submit_audit_proposals",
                {"run_id": run_id, "idempotency_key": "live-mix", "items": [good, bad]},
                ids,
            )
            self.assertEqual(submitted["staged_count"], 1)
            self.assertEqual(submitted["results"][0]["status"], "staged")
            self.assertEqual(submitted["results"][1]["status"], "rejected")
            self.assertEqual(
                submitted["results"][1]["errors"][0]["code"], "QUESTION_OUT_OF_RUN"
            )

            status = self._rpc(
                db, token, "get_audit_status", {"run_id": run_id}, ids,
            )
            self.assertEqual(status["checked_count"], 2)
            self.assertEqual(status["snapshot_question_count"], 2)
            self.assertEqual(status["candidate_count"], 1)

            done = self._rpc(
                db, token, "finish_bank_audit",
                {"run_id": run_id, "cursor": status["cursor"]}, ids,
            )
            self.assertEqual(done["status"], "completed")
            self.assertFalse(done["is_partial"])
            self.assertEqual(done["candidate_count"], 1)

            replay = self._rpc(
                db, token, "submit_audit_proposals",
                {"run_id": run_id, "idempotency_key": "live-mix", "items": [good, bad]},
                ids,
            )
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["results"], submitted["results"])

    def test_unread_finish_rejected_on_postgres(self) -> None:
        """Q77 在真库上：未读页就报上界游标的 finish 被服务端游标核对拒绝。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)
            with self.assertRaises(ToolInputError) as ctx:
                ai_audit.finish_run(
                    db, run_id=run_id, token_id=token_id, cursor=max(QUESTION_IDS)
                )
            self.assertEqual(ctx.exception.code, "INVALID_CURSOR")

    # -------------------------------------------------------- Q75 统计

    def test_risk_flag_counts_on_postgres(self) -> None:
        """Q75：0/1/多种风险标记候选在 PG 上的 status/finish 计数。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)
            ai_audit.get_audit_page(db, run_id=run_id, token_id=token_id, cursor=0)
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=token_id, idempotency_key="flags",
                items=[
                    {
                        "idempotency_key": "f0", "question_id": QUESTION_IDS[0],
                        "kind": "suspected_issue", "citations": [],
                    },
                    {
                        "idempotency_key": "f1", "question_id": QUESTION_IDS[1],
                        "kind": "suspected_issue", "citations": [],
                        "risk_flags": ["insufficient_evidence"],
                    },
                ],
            )
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=token_id, idempotency_key="flags2",
                items=[
                    {
                        "idempotency_key": "f2", "question_id": QUESTION_IDS[0],
                        "kind": "suspected_issue", "citations": [],
                        "risk_flags": ["insufficient_evidence", "source_conflict"],
                    },
                ],
            )
            status = ai_audit.audit_status(db, run_id=run_id, token_id=token_id)
            self.assertEqual(status["candidate_count"], 3)
            self.assertEqual(status["suspected_count"], 3)
            self.assertEqual(status["insufficient_evidence_count"], 2)
            self.assertEqual(status["source_conflict_count"], 1)
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=token_id,
                cursor=status["cursor"], partial=True,
            )
            self.assertEqual(done["candidate_count"], 3)
            self.assertEqual(done["insufficient_evidence_count"], 2)
            self.assertEqual(done["source_conflict_count"], 1)

    # ------------------------------------------------- Q77 稀疏 ID 计数

    def test_sparse_ids_counted_on_postgres(self) -> None:
        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)
            status = ai_audit.audit_status(db, run_id=run_id, token_id=token_id)
            self.assertEqual(status["max_question_id"], max(QUESTION_IDS))
            self.assertEqual(status["snapshot_question_count"], 2)
            self.assertEqual(
                status["explanations_skipped_source_unavailable"], 0,
                "ready 资料下没有跳过解析",
            )
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=token_id, cursor=0, partial=True
            )
            self.assertEqual(done["checked_count"], 0)
            self.assertEqual(done["snapshot_question_count"], 2)

    # --------------------------------------------- Q78 真库并发幂等

    def test_concurrent_same_batch_key_on_postgres(self) -> None:
        """双连接屏障模拟同批次键并发：唯一索引兜底，输家整体重放。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)
            question = db.get(Question, QUESTION_IDS[0])
            item = {
                "idempotency_key": "race-item", "question_id": QUESTION_IDS[0],
                "kind": "format_fix",
                "candidate": {
                    "base_question_hash": base_question_hash(question),
                    # Q116：无引用候选只能做纯排版变换。
                    "after": {"content": question.content + "。"},
                },
                "citations": [],
            }
            self._run_race(run_id, token_id, item, ("batch-a", "batch-a"), same_batch=True)
            self.assertEqual(self._item_count(run_id), 1)

    def test_concurrent_same_item_key_on_postgres(self) -> None:
        """不同批次键、同条目键并发：冲突条目在 SAVEPOINT 里改报 duplicate，
        不牵连批次其余部分（批次/条目冲突分别处理）。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)
            item = {
                "idempotency_key": "same-item", "question_id": QUESTION_IDS[0],
                "kind": "suspected_issue", "summary": "并发同条目键", "citations": [],
            }
            outcomes = self._run_race(
                run_id, token_id, item, ("batch-a", "batch-b"), same_batch=False
            )
            statuses = sorted(o["results"][0]["status"] for o in outcomes)
            self.assertEqual(statuses, ["duplicate", "staged"])
            duplicate = next(
                r for o in outcomes for r in o["results"] if r["status"] == "duplicate"
            )
            staged = next(
                r for o in outcomes for r in o["results"] if r["status"] == "staged"
            )
            self.assertEqual(duplicate["proposal_id"], staged["proposal_id"])
            self.assertEqual(self._item_count(run_id), 1)

    # ------------------------------------------------- Q82 确认制游标

    def test_redelivery_and_finish_replay_on_postgres(self) -> None:
        """Q82 真库故障注入：提交成功但响应丢失 → 旧游标重试幂等重取
        同一页（进度不动）→ 正常确认续跑 → finish 重放返回原终态。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token, token_id = self._token(db)
            ids = itertools.count(1)
            run_id = self._start(db, token_id)

            page1 = self._rpc(
                db, token, "get_audit_page",
                {"run_id": run_id, "cursor": 0, "limit": 1}, ids,
            )
            self.assertEqual(
                [i["question_id"] for i in page1["items"]], [QUESTION_IDS[0]]
            )
            # —— 响应丢失：客户端重传已知游标 0 ——
            retry = self._rpc(
                db, token, "get_audit_page",
                {"run_id": run_id, "cursor": 0, "limit": 1}, ids,
            )
            self.assertTrue(retry["redelivered"])
            self.assertEqual(retry["items"], page1["items"])
            self.assertEqual(retry["checked_so_far"], 0, "重取不推进进度")
            # status 续跑视角：进度停在确认点。
            status_mid = self._rpc(
                db, token, "get_audit_status", {"run_id": run_id}, ids,
            )
            self.assertEqual(status_mid["checked_count"], 0)
            # —— 正常确认 + 续跑到读完 ——
            page2 = self._rpc(
                db, token, "get_audit_page",
                {"run_id": run_id, "cursor": page1["next_cursor"]}, ids,
            )
            self.assertEqual(
                [i["question_id"] for i in page2["items"]], [QUESTION_IDS[1]]
            )
            page3 = self._rpc(
                db, token, "get_audit_page",
                {"run_id": run_id, "cursor": page2["next_cursor"]}, ids,
            )
            self.assertEqual(page3["items"], [])
            status = self._rpc(
                db, token, "get_audit_status", {"run_id": run_id}, ids,
            )
            self.assertEqual(status["checked_count"], 2)
            done = self._rpc(
                db, token, "finish_bank_audit",
                {"run_id": run_id, "cursor": page3["confirmed_cursor"]}, ids,
            )
            self.assertEqual(done["status"], "completed")
            self.assertFalse(done["is_partial"])
            # —— finish 响应丢失：同游标重试幂等返回原终态 ——
            replay = self._rpc(
                db, token, "finish_bank_audit",
                {"run_id": run_id, "cursor": page3["confirmed_cursor"]}, ids,
            )
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["status"], "completed")
            self.assertEqual(replay["checked_count"], done["checked_count"])

    # --------------------------------------------- Q86 聚合不物化

    def test_aggregate_counts_many_batches_on_postgres(self) -> None:
        """Q86：多批次累计候选下 status/finish 的计数走 PG 聚合
        （count(*) FILTER + jsonb @>），与逐行物化口径一致。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)
            ai_audit.get_audit_page(db, run_id=run_id, token_id=token_id, cursor=0)
            for batch_no in range(4):
                ai_audit.submit_proposals(
                    db, run_id=run_id, token_id=token_id,
                    idempotency_key=f"agg-{batch_no}",
                    items=[
                        {
                            "idempotency_key": f"agg-{batch_no}-{slot}",
                            "question_id": QUESTION_IDS[slot % 2],
                            "kind": "suspected_issue",
                            "citations": [],
                            "risk_flags": (
                                ["insufficient_evidence"] if slot % 2 else []
                            ),
                        }
                        for slot in range(3)
                    ],
                )
            status = ai_audit.audit_status(db, run_id=run_id, token_id=token_id)
            self.assertEqual(status["candidate_count"], 12)
            self.assertEqual(status["suspected_count"], 12)
            # slot % 2 只在 slot=1 时带 insufficient_evidence → 每批 1 项 × 4 批。
            self.assertEqual(status["insufficient_evidence_count"], 4)
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=token_id,
                cursor=status["cursor"], partial=True,
            )
            self.assertEqual(done["candidate_count"], 12)
            self.assertEqual(done["insufficient_evidence_count"], 4)

    # --------------------------------------------- Q87 冻结快照分母

    def test_deleted_question_disclosed_on_postgres(self) -> None:
        """Q87 真库：运行中删除题目不静默缩小分母 —— 快照总数冻结，
        missing 单独披露，现存未读为 0 时收尾仍判完整。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=token_id, cursor=0
            )
            self.assertEqual(page["snapshot_question_count"], 2)
            question = db.get(Question, QUESTION_IDS[1])
            db.delete(question)
            db.commit()
            status = ai_audit.audit_status(db, run_id=run_id, token_id=token_id)
            self.assertEqual(
                status["snapshot_question_count"], 2, "分母不随删除缩水"
            )
            self.assertEqual(status["missing_question_count"], 1)
            # 交付未确认：remaining 按确认点算（Q82），现存 1 题已交付未确认。
            self.assertEqual(status["remaining_question_count"], 1)
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=token_id, cursor=page["next_cursor"]
            )
            self.assertFalse(done["is_partial"])
            self.assertEqual(done["missing_question_count"], 1)
            self.assertEqual(done["checked_count"], 1)

    # --------------------------------------------- Q89 并发取页游标

    def test_concurrent_page_fetch_same_cursor_on_postgres(self) -> None:
        """Q89：双连接屏障同时以 cursor=0 取页（不同 limit）——行锁
        串行化后两者拿到**同一已交付页**（其一为 redelivered），任一成功
        响应的 next_cursor 都可以被下一个请求使用，不会 INVALID_CURSOR。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)

        barrier = threading.Barrier(2)
        outcomes: list[dict] = []

        def worker(limit: int) -> None:
            with Session(self.engine) as session:
                barrier.wait()
                outcomes.append(
                    ai_audit.get_audit_page(
                        session, run_id=run_id, token_id=token_id,
                        cursor=0, limit=limit,
                    )
                )

        threads = [
            threading.Thread(target=worker, args=(limit,))
            for limit in (1, 2)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(len(outcomes), 2)
        first, second = outcomes
        self.assertEqual(
            [i["question_id"] for i in first["items"]],
            [i["question_id"] for i in second["items"]],
            "并发同 cursor 请求返回同一已交付页",
        )
        self.assertEqual(first["next_cursor"], second["next_cursor"])
        self.assertEqual(
            sorted(o["redelivered"] for o in outcomes), [False, True],
            "一个是首次交付、一个是未确认页重取",
        )
        # 任一成功响应的 cursor 都能继续：不出现 INVALID_CURSOR。
        # 交付页内容取决于哪个线程先拿到行锁（limit=1 交付 [93001]、
        # limit=2 交付全部成员），因此后续断言以实际交付页为基准，
        # 不依赖线程调度顺序。
        first_items = [i["question_id"] for i in first["items"]]
        with Session(self.engine) as follow:
            nxt = ai_audit.get_audit_page(
                follow, run_id=run_id, token_id=token_id,
                cursor=first["next_cursor"],
            )
            self.assertFalse(nxt["redelivered"], "新游标取页是推进不是重放")
            self.assertEqual(
                sorted(i["question_id"] for i in nxt["items"]),
                sorted(set(QUESTION_IDS) - set(first_items)),
                "回传 next_cursor 确认已交付页后，交付剩余未读成员",
            )
            # 继续推进直到取空：cursor 链上任何一环都不 INVALID_CURSOR。
            follow_up_cursor = nxt["next_cursor"]
            if follow_up_cursor is None:
                # 交付页已覆盖全部成员（limit=2 先到）：确认点即上界。
                follow_up_cursor = first["next_cursor"]
            again = ai_audit.get_audit_page(
                follow, run_id=run_id, token_id=token_id,
                cursor=follow_up_cursor,
            )
            self.assertEqual(
                [i["question_id"] for i in again["items"]], [],
                "交付/确认全部成员后取页为空",
            )

    # --------------------------------- Q90 失败收尾经 MCP 入口不改游标

    def test_incomplete_finish_via_mcp_keeps_cursors_on_postgres(self) -> None:
        """Q90：从 MCP 请求入口（_handle_payload）发起的失败收尾 ——
        AUDIT_INCOMPLETE 返回前后两个游标与 status 都不变，
        工具业务错误不被审计提交夹带落库。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token, token_id = self._token(db)
            ids = itertools.count(1)
            run_id = self._start(db, token_id)
            page = self._rpc(
                db, token, "get_audit_page",
                {"run_id": run_id, "cursor": 0, "limit": 1}, ids,
            )
            self.assertEqual(
                [i["question_id"] for i in page["items"]], [QUESTION_IDS[0]]
            )
            body = {
                "jsonrpc": "2.0", "id": next(ids), "method": "tools/call",
                "params": {
                    "name": "finish_bank_audit",
                    "arguments": {"run_id": run_id, "cursor": page["next_cursor"]},
                },
            }
            response = mcp_module._handle_payload(
                db, token, json.dumps(body).encode()
            )
            self.assertEqual(response.status_code, 200)
            structured = json.loads(response.body)["result"]["structuredContent"]
            self.assertTrue(structured.get("isError"))
            # 分发层把错误负载打平进 structuredContent：{"isError": true,
            # "error": {...}}（成功负载之外没有 payload 包裹层）。
            self.assertEqual(structured["error"]["code"], "AUDIT_INCOMPLETE")
        # 全新会话核对持久状态：失败收尾没有改写任何游标。
        with Session(self.engine) as fresh:
            run = fresh.get(AiAuditRun, run_id)
            self.assertEqual(int(run.confirmed_cursor_question_id), 0)
            self.assertEqual(int(run.cursor_question_id), page["next_cursor"])
            self.assertEqual(run.status, "running")

    # -------------------------------------- Q91 成员快照（真库）

    def test_membership_freezes_scope_on_postgres(self) -> None:
        """Q91 真库：运行中移入的外部题不进旧 run、移出成员计入
        missing —— 取页与计数都以成员快照为准（与 ID 高低无关）。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            # 复用 OTHER_BANK 的既有题 93999 作为"外部库成员"。
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=token_id, cursor=0
            )
            self.assertEqual(
                sorted(i["question_id"] for i in page["items"]),
                sorted(QUESTION_IDS),
            )
            # 运行中：成员 93001 移出到 OTHER_BANK；把 OTHER_BANK 的
            # 93999 移入 BANK —— 无论 ID 高低，成员快照外一律不可见。
            db.get(Question, QUESTION_IDS[0]).bank_id = OTHER_BANK
            db.get(Question, OTHER_BANK_QUESTION_ID).bank_id = BANK
            db.commit()
            status = ai_audit.audit_status(db, run_id=run_id, token_id=token_id)
            self.assertEqual(status["snapshot_question_count"], 2)
            self.assertEqual(status["missing_question_count"], 1)
            self.assertEqual(status["remaining_question_count"], 1)
            # 重取未确认页：只剩现存成员 93005，93999 不可见。
            again = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=token_id, cursor=0
            )
            self.assertTrue(again["redelivered"])
            self.assertEqual(
                [i["question_id"] for i in again["items"]], [QUESTION_IDS[1]]
            )
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=token_id, cursor=page["next_cursor"]
            )
            self.assertFalse(done["is_partial"])
            self.assertEqual(done["missing_question_count"], 1)
            self.assertEqual(done["checked_count"], 1)

    def _run_race(
        self,
        run_id: int,
        token_id: int,
        item: dict,
        batch_keys: tuple[str, str],
        *,
        same_batch: bool,
    ) -> list[dict]:
        """双连接 + 线程屏障：两个连接同时提交，返回两份批次结果。"""

        barrier = threading.Barrier(2)
        outcomes: list[dict] = []

        def worker(batch_key: str) -> None:
            with Session(self.engine) as session:
                barrier.wait()
                outcomes.append(
                    ai_audit.submit_proposals(
                        session, run_id=run_id, token_id=token_id,
                        idempotency_key=batch_key, items=[item],
                    )
                )

        threads = [threading.Thread(target=worker, args=(k,)) for k in batch_keys]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(len(outcomes), 2)
        if same_batch:
            fresh = [o for o in outcomes if not o["replayed"]]
            replayed = [o for o in outcomes if o["replayed"]]
            self.assertEqual(len(fresh), 1, "恰好一个赢家真正落库")
            self.assertEqual(len(replayed), 1, "输家整体重放")
            self.assertEqual(replayed[0]["results"], fresh[0]["results"])
        return outcomes

    # ------------------------- Q93/Q94 run 事务边界（取页/收尾/提交互斥）

    def _run_in_thread(self, fn) -> tuple[threading.Thread, list[BaseException]]:
        """Q97：线程体异常显式收集 —— 工作线程失败不能再被静默吞掉，
        主线程 join 后统一断言。"""

        errors: list[BaseException] = []

        def wrapper() -> None:
            try:
                fn()
            except BaseException as exc:  # noqa: BLE001 - 测试取证用
                errors.append(exc)

        return threading.Thread(target=wrapper), errors

    def _wait_for_blocked_session(
        self,
        timeout: float = 10.0,
        *,
        expected_blocker_pid: int | None = None,
        blocked_table: str | None = None,
    ) -> int | None:
        """Q97（第十二轮审计补证）：轮询 pg_stat_activity，确认当前库里
        存在**真实阻塞在锁上**的会话并返回其 PID（超时返回 None）。

        相比第十二轮之前「只按数据库筛选」的版本，这里补上两条身份绑定：

        - `expected_blocker_pid`：持锁方连接的 `pg_backend_pid()`（测试里
          提前记录），阻塞者的 `pg_blocking_pids` 必须**包含该 PID** ——
          证明「阻塞方与持锁方」确实是这一对会话，而不是库里恰好有
          别的阻塞；
        - `blocked_table`：等待者的**未授予锁**必须落在这张表上 ——
          证明阻塞点就是预期的临界资源（如成员 INSERT…SELECT 的目标表），
          而不是同库中其他无关锁。"""

        conditions = [
            "a.datname = current_database()",
            "cardinality(pg_blocking_pids(a.pid)) > 0",
        ]
        params: dict[str, int] = {}
        if expected_blocker_pid is not None:
            conditions.append(":blocker = ANY(pg_blocking_pids(a.pid))")
            params["blocker"] = expected_blocker_pid
        join = "JOIN pg_locks l ON l.pid = a.pid AND NOT l.granted" if blocked_table else ""
        if blocked_table:
            # 表名是测试内常量，直接内联（绑定参数 + ::regclass 转型在
            # text() 里易被误拆）。
            conditions.append(f"l.relation = '{blocked_table}'::regclass")
        statement = text(
            "SELECT a.pid FROM pg_stat_activity a "
            + join
            + " WHERE " + " AND ".join(conditions) +
            " ORDER BY a.pid LIMIT 1"
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self.engine.connect() as conn:
                row = conn.execute(statement, params).first()
            if row is not None:
                return int(row[0])
            time.sleep(0.02)
        return None

    def test_page_after_concurrent_finish_is_closed_on_postgres(self) -> None:
        """Q93 时序 A（Q97 可证明交错）：收尾先提交、取页后获锁 ——
        取页会话被 pg_blocking_pids 观测到**真实阻塞**在 run 行锁上
        （即已读过 running 旧状态），收尾提交释放锁后取页锁后重检到
        completed，必须 RUN_CLOSED，且不交付题目、不改写任何游标。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)

        lock_held = threading.Event()
        release = threading.Event()
        outcome: dict = {}
        holder: dict = {}  # 第十二轮审计：持锁方连接 PID，用于阻塞方身份绑定

        def finisher() -> None:
            with Session(self.engine) as session:
                holder["pid"] = int(
                    session.execute(text("SELECT pg_backend_pid()")).scalar_one()
                )
                session.execute(
                    select(AiAuditRun.id)
                    .where(AiAuditRun.id == run_id)
                    .with_for_update()
                )
                lock_held.set()
                self.assertTrue(release.wait(timeout=10), "等待取页方进入锁等待")
                # partial 收尾真正落终态：status=completed，游标不动（0）。
                ai_audit.finish_run(
                    session, run_id=run_id, token_id=token_id,
                    cursor=0, partial=True,
                )

        def pager() -> None:
            try:
                with Session(self.engine) as blocked:
                    # _own_run 读到 running（收尾尚未提交），随后阻塞在
                    # run 行锁上；锁释放后锁后重检必须看到 completed。
                    ai_audit.get_audit_page(
                        blocked, run_id=run_id, token_id=token_id, cursor=0
                    )
            except ToolInputError as exc:
                outcome["code"] = exc.code

        finisher_t, finisher_errors = self._run_in_thread(finisher)
        finisher_t.start()
        self.assertTrue(lock_held.wait(timeout=5), "收尾线程应先持有 run 行锁")
        pager_t, pager_errors = self._run_in_thread(pager)
        pager_t.start()
        self.assertIsNotNone(
            self._wait_for_blocked_session(expected_blocker_pid=holder["pid"]),
            "取页会话应真实阻塞在收尾方的 run 行锁上（PID 已绑定持锁方）",
        )
        release.set()
        pager_t.join(timeout=30)
        finisher_t.join(timeout=30)
        self.assertEqual(pager_errors, [], "取页线程不得有未预期异常")
        self.assertEqual(finisher_errors, [], "收尾线程不得有未预期异常")
        self.assertEqual(outcome.get("code"), "RUN_CLOSED")
        with Session(self.engine) as verify:
            run = verify.get(AiAuditRun, run_id)
            self.assertEqual(run.status, "completed")
            self.assertEqual(int(run.confirmed_cursor_question_id), 0)
            self.assertEqual(int(run.cursor_question_id), 0)

    def test_finish_after_page_delivery_includes_page_on_postgres(self) -> None:
        """Q93 时序 B（Q97 可证明交错）：取页先提交、收尾后获锁 ——
        取页会话持锁并被观测，收尾会话**真实阻塞**在锁上；取页提交
        整库交付后收尾才获锁，锁后读到 delivered 并完成完整收尾
        （checked = 全部成员），响应与最终行都核对。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)

        lock_held = threading.Event()
        release = threading.Event()
        holder: dict = {}  # 第十二轮审计：持锁方连接 PID，用于阻塞方身份绑定

        def pager() -> None:
            with Session(self.engine) as session:
                holder["pid"] = int(
                    session.execute(text("SELECT pg_backend_pid()")).scalar_one()
                )
                session.execute(
                    select(AiAuditRun.id)
                    .where(AiAuditRun.id == run_id)
                    .with_for_update()
                )
                lock_held.set()
                self.assertTrue(release.wait(timeout=10), "等待收尾方进入锁等待")
                page = ai_audit.get_audit_page(
                    session, run_id=run_id, token_id=token_id, cursor=0
                )
                self.assertEqual(len(page["items"]), 2)

        def finisher() -> None:
            # 真实客户端重试模式：收尾入口（_own_run）在锁前完成，随后
            # 阻塞在 run 行锁上；持锁的取页提交整库交付并释放锁后，
            # 第一次收尾（旧 cursor）锁后重检得 AUDIT_INCOMPLETE（Q90：
            # 失败收尾不改状态），重读 status 后按新 delivered 完整收尾。
            with Session(self.engine) as session:
                status = ai_audit.audit_status(
                    session, run_id=run_id, token_id=token_id
                )
                with self.assertRaises(ToolInputError) as ctx:
                    ai_audit.finish_run(
                        session, run_id=run_id, token_id=token_id,
                        cursor=status["cursor"],
                    )
                self.assertEqual(ctx.exception.code, "AUDIT_INCOMPLETE")
                status = ai_audit.audit_status(
                    session, run_id=run_id, token_id=token_id
                )
                done = ai_audit.finish_run(
                    session, run_id=run_id, token_id=token_id,
                    cursor=status["cursor"],
                )
            self.assertFalse(done["is_partial"])
            self.assertEqual(done["status"], "completed")
            self.assertEqual(done["checked_count"], 2, "先交付的页被收尾确认")

        pager_t, pager_errors = self._run_in_thread(pager)
        pager_t.start()
        self.assertTrue(lock_held.wait(timeout=5), "取页线程应先持有 run 行锁")
        finisher_t, finisher_errors = self._run_in_thread(finisher)
        finisher_t.start()
        self.assertIsNotNone(
            self._wait_for_blocked_session(expected_blocker_pid=holder["pid"]),
            "收尾会话应真实阻塞在取页方的 run 行锁上（PID 已绑定持锁方）",
        )
        release.set()
        pager_t.join(timeout=30)
        finisher_t.join(timeout=30)
        self.assertEqual(pager_errors, [], "取页线程不得有未预期异常")
        self.assertEqual(finisher_errors, [], "收尾线程不得有未预期异常")
        with Session(self.engine) as verify:
            run = verify.get(AiAuditRun, run_id)
            self.assertEqual(run.status, "completed")
            self.assertEqual(int(run.confirmed_cursor_question_id), int(run.max_question_id))

    def test_submit_and_finish_race_serialized_on_postgres(self) -> None:
        """Q94：候选提交与收尾共用 run 行锁 —— 收尾先提交时新键被
        RUN_CLOSED 拒绝且不落库；提交先完成时 finish 的最终统计包含它；
        同键幂等重放在 closed 后仍然可用。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_id = self._start(db, token_id)

        holder: dict = {}  # 第十二轮审计：持锁方连接 PID，用于阻塞方身份绑定

        def finisher() -> None:
            with Session(self.engine) as session:
                holder["pid"] = int(
                    session.execute(text("SELECT pg_backend_pid()")).scalar_one()
                )
                session.execute(
                    select(AiAuditRun.id)
                    .where(AiAuditRun.id == run_id)
                    .with_for_update()
                )
                lock_held.set()
                self.assertTrue(release.wait(timeout=10), "等待提交方进入锁等待")
                ai_audit.finish_run(
                    session, run_id=run_id, token_id=token_id,
                    cursor=0, partial=True,
                )

        lock_held = threading.Event()
        release = threading.Event()
        outcome: dict = {}

        def submitter() -> None:
            try:
                with Session(self.engine) as blocked:
                    # 提交侧阻塞在锁上（阻塞由 pg_blocking_pids 观测）；
                    # 收尾提交后锁后重检到 completed，新键必须
                    # RUN_CLOSED（不是先建批次再被拒）。
                    ai_audit.submit_proposals(
                        blocked, run_id=run_id, token_id=token_id,
                        idempotency_key="race-new-key",
                        items=[{
                            "idempotency_key": "race-item-1",
                            "question_id": QUESTION_IDS[0],
                            "kind": "suspected_issue",
                            "citations": [],
                        }],
                    )
            except ToolInputError as exc:
                outcome["code"] = exc.code

        finisher_t, finisher_errors = self._run_in_thread(finisher)
        finisher_t.start()
        self.assertTrue(lock_held.wait(timeout=5))
        submitter_t, submitter_errors = self._run_in_thread(submitter)
        submitter_t.start()
        self.assertIsNotNone(
            self._wait_for_blocked_session(expected_blocker_pid=holder["pid"]),
            "提交会话应真实阻塞在收尾方的 run 行锁上（PID 已绑定持锁方）",
        )
        release.set()
        submitter_t.join(timeout=30)
        finisher_t.join(timeout=30)
        self.assertEqual(finisher_errors, [], "收尾线程不得有未预期异常")
        self.assertEqual(submitter_errors, [], "提交线程不得有未预期异常")
        self.assertEqual(outcome.get("code"), "RUN_CLOSED")
        with Session(self.engine) as verify:
            leftover = (
                verify.query(AiProposalBatch)
                .filter(
                    AiProposalBatch.run_id == run_id,
                    AiProposalBatch.idempotency_key == "race-new-key",
                )
                .first()
            )
            self.assertIsNone(leftover, "关闭后的新键不得留下任何批次")

        # —— 提交先完成（Q97 可证明交错）：提交会话持锁，收尾会话真实
        # 阻塞在锁上；提交提交并释放锁后，收尾锁后读到的最终统计必然
        # 包含先落库的批次 ——
        with Session(self.engine) as db:
            run_id2 = self._start(db, token_id)

        submit_held = threading.Event()
        submit_release = threading.Event()
        submitter_pid: dict = {}  # 第十二轮审计：持锁方连接 PID，用于阻塞方身份绑定

        def submitter2() -> None:
            with Session(self.engine) as session:
                submitter_pid["pid"] = int(
                    session.execute(text("SELECT pg_backend_pid()")).scalar_one()
                )
                session.execute(
                    select(AiAuditRun.id)
                    .where(AiAuditRun.id == run_id2)
                    .with_for_update()
                )
                submit_held.set()
                self.assertTrue(submit_release.wait(timeout=10))
                ai_audit.submit_proposals(
                    session, run_id=run_id2, token_id=token_id,
                    idempotency_key="race-batch-1",
                    items=[{
                        "idempotency_key": "race-item-2",
                        "question_id": QUESTION_IDS[0],
                        "kind": "suspected_issue",
                        "citations": [],
                    }],
                )

        def finisher2() -> None:
            with Session(self.engine) as session:
                done = ai_audit.finish_run(
                    session, run_id=run_id2, token_id=token_id,
                    cursor=0, partial=True,
                )
                self.assertEqual(
                    done["candidate_count"], 1, "最终统计包含先落库的候选"
                )

        submitter2_t, submitter2_errors = self._run_in_thread(submitter2)
        submitter2_t.start()
        self.assertTrue(submit_held.wait(timeout=5))
        finisher2_t, finisher2_errors = self._run_in_thread(finisher2)
        finisher2_t.start()
        self.assertIsNotNone(
            self._wait_for_blocked_session(expected_blocker_pid=submitter_pid["pid"]),
            "收尾会话应真实阻塞在提交方的 run 行锁上（PID 已绑定持锁方）",
        )
        submit_release.set()
        submitter2_t.join(timeout=30)
        finisher2_t.join(timeout=30)
        self.assertEqual(submitter2_errors, [], "提交线程不得有未预期异常")
        self.assertEqual(finisher2_errors, [], "收尾线程不得有未预期异常")
        # 同键幂等重放在 closed 后仍然可用（AC-AI-28）。
        with Session(self.engine) as session:
            replay = ai_audit.submit_proposals(
                session, run_id=run_id2, token_id=token_id,
                idempotency_key="race-batch-1",
                items=[{
                    "idempotency_key": "race-item-2",
                    "question_id": QUESTION_IDS[0],
                    "kind": "suspected_issue",
                    "citations": [],
                }],
            )
        self.assertTrue(replay["replayed"])

    # --------------------------- Q96 锁外过期不覆盖并发写入（真库）

    def _age_run(self, run_id: int, days: float = 8.0) -> None:
        """把 run 的活动时间拨到 days 天前，制造临界过期的 running。"""

        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE ai_audit_runs SET last_activity_at = :t WHERE id = :r"
                ),
                {
                    "t": datetime.now(timezone.utc) - timedelta(days=days),
                    "r": run_id,
                },
            )

    def test_stale_expiry_never_overwrites_concurrent_writer_on_postgres(self) -> None:
        """Q96：惰性过期用条件 UPDATE（status='running' 且活动时间等于
        读到的值）—— 旧 running 读取之后：
        ① 另一会话先完成收尾 → 条件不匹配，终态不被改成 expired；
        ② 另一会话先推进活动时间 → 活跃 run 不被误过期；
        ③ 无并发时过期功能本身不回退（真过期仍落 expired）。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]
            run_done = self._start(db, token_id)
            run_touched = self._start(db, token_id)
            run_plain = self._start(db, token_id)
        for aged_id in (run_done, run_touched, run_plain):
            self._age_run(aged_id)

        # ① 旧 running 读取之后，另一会话先完成收尾。真实竞态里收尾方
        # 的读取发生在活动时间越限之前、提交在其后 —— 用等价的终态提交
        # 表示该会话的落库（finish_run 自身的 _own_run 在越限后调用会
        # 先行过期，那是另一条正确路径，不属本竞态）。
        with Session(self.engine) as stale:
            old_run = stale.get(AiAuditRun, run_done)  # 旧快照：running + 旧活动时间
            self.assertEqual(old_run.status, "running")
            with self.engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE ai_audit_runs SET status = 'completed',"
                        " is_partial = true, completed_at = now() WHERE id = :r"
                    ),
                    {"r": run_done},
                )
            # 过期路径（与 _own_run 内同一生产函数）在旧 ORM 对象上执行。
            refreshed = ai_audit._refresh_run(stale, old_run)
            self.assertEqual(
                refreshed.status, "completed",
                "条件 UPDATE 不得把并发提交的 completed 覆盖成 expired",
            )
        with Session(self.engine) as verify:
            self.assertEqual(verify.get(AiAuditRun, run_done).status, "completed")

        # ② 旧 running 读取之后，另一会话先推进活动时间（取页/提交的
        # 锁内正常写入，同样以其提交表示）。
        with Session(self.engine) as stale:
            old_run = stale.get(AiAuditRun, run_touched)
            self.assertEqual(old_run.status, "running")
            with self.engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE ai_audit_runs SET last_activity_at = now()"
                        " WHERE id = :r"
                    ),
                    {"r": run_touched},
                )
            refreshed = ai_audit._refresh_run(stale, old_run)
            self.assertEqual(
                refreshed.status, "running",
                "刚恢复活跃的 run 不得被旧快照的过期路径误杀",
            )
        with Session(self.engine) as verify:
            self.assertEqual(verify.get(AiAuditRun, run_touched).status, "running")

        # ③ 无并发：过期功能本身不回退。
        with Session(self.engine) as stale:
            old_run = stale.get(AiAuditRun, run_plain)
            refreshed = ai_audit._refresh_run(stale, old_run)
            self.assertEqual(refreshed.status, "expired", "真过期仍要落 expired")
        with Session(self.engine) as verify:
            self.assertEqual(verify.get(AiAuditRun, run_plain).status, "expired")

    # ----------------------------- Q95 启动快照原子性（真库）

    def test_start_snapshot_matches_member_rows_on_postgres(self) -> None:
        """Q95：启动的上界与成员在**同一语句**内取得、总数从成员行
        派生 —— 并发移库穿插下，冻结总数恒等于成员行数、
        max_question_id 恒等于成员行上界，进度永不超分母。

        第十二轮审计：确定性的移库/成员插入交错取证由
        `test_start_snapshot_move_commit_barriers_on_postgres` 承担
        （双连接屏障 + PID 绑定）；本用例保留为持续移库压力下的
        不变量抽查（移库线程与 start_run 自由竞争）。"""

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]

        stop = threading.Event()
        # Q97：移库线程的异常显式收集、每次提交的归属记录在案 ——
        # 事后核对成员 ID 集合与移库历史一致，而不是只靠时间碰撞。
        mover_errors: list[BaseException] = []
        moves: list[tuple[int, int]] = []  # (question_id, 移入的 bank)
        moves_lock = threading.Lock()

        def mover() -> None:
            # 反复把边界题 93005 在两个库之间移动，制造「COUNT 与
            # 成员 INSERT 之间被并发写入穿插」的窗口压力。
            try:
                with Session(self.engine) as session:
                    while not stop.is_set():
                        question = session.get(Question, QUESTION_IDS[1])
                        if question is not None:
                            question.bank_id = (
                                OTHER_BANK if question.bank_id == BANK else BANK
                            )
                            session.commit()
                            with moves_lock:
                                moves.append((QUESTION_IDS[1], question.bank_id))
                        time.sleep(0.005)
            except BaseException as exc:  # noqa: BLE001 - 线程异常显式上交
                mover_errors.append(exc)

        mover_thread = threading.Thread(target=mover)
        mover_thread.start()
        try:
            for _ in range(6):
                with Session(self.engine) as session:
                    run_id = self._start(session, token_id)
                    member_ids = [
                        int(row[0])
                        for row in session.execute(
                            text(
                                "SELECT question_id FROM ai_audit_run_questions"
                                " WHERE run_id = :r ORDER BY question_id"
                            ),
                            {"r": run_id},
                        )
                    ]
                    run = session.get(AiAuditRun, run_id)
                    self.assertEqual(
                        int(run.snapshot_question_count), len(member_ids),
                        "冻结总数恒等于成员行数",
                    )
                    self.assertEqual(
                        int(run.max_question_id),
                        max(member_ids) if member_ids else 0,
                        "上界恒等于成员行上界",
                    )
                    # 成员 ID 集合核对：只可能是已知题 —— 93001 从未移动
                    # 必然在成员里；93005 是否在成员取决于移库线程当时的
                    # 提交状态（提交与记录之间允许微小窗口，故只做集合
                    # 约束，不做逐次归属对账）。
                    self.assertIn(QUESTION_IDS[0], member_ids)
                    self.assertLessEqual(
                        set(member_ids), set(QUESTION_IDS),
                        "成员集合只能是本测试已知的题目，不得混入外部题",
                    )
        finally:
            stop.set()
            mover_thread.join(timeout=30)
        self.assertEqual(mover_errors, [], "移库线程不得有未预期异常")
        self.assertGreater(len(moves), 0, "移库线程应实际发生过移入/移出")
        # 收尾核对：任取一个 run，取页交付数不超过冻结分母。
        with Session(self.engine) as session:
            run_id = self._start(session, token_id)
            page = ai_audit.get_audit_page(
                session, run_id=run_id, token_id=token_id, cursor=0
            )
            run = session.get(AiAuditRun, run_id)
            self.assertLessEqual(
                len(page["items"]), int(run.snapshot_question_count),
                "交付数不超过冻结分母",
            )

    def test_start_snapshot_move_commit_barriers_on_postgres(self) -> None:
        """Q95/Q97（第十二轮审计补证判据）：移库提交与成员
        `INSERT … SELECT` 的**确定性双连接屏障** —— 三个场景各自用
        「PID 绑定的锁等待观测」证明交错位置，成员集合与总数/上界
        逐场景断言（替换上一轮 `len(moves)>0` 的时间碰撞式取证）：

        - 场景 1（提交在成员插入**前**）：屏障会话以 `LOCK TABLE
          ai_audit_runs IN SHARE MODE` 挡住 start_run 的首条写语句
          （run 行 INSERT 需 RowExclusive，与 SHARE 冲突），start_run
          真实阻塞且阻塞方绑定为屏障会话；移库在该窗口内提交 →
          成员必然是**移库后**的完整快照（93005 已移出，只剩 93001）。
        - 场景 2（提交在成员插入**后**）：屏障会话先以非成员题
          （93999，不在任何 run 成员里）的行锁开启并发事务并核实其
          `idle in transaction` 状态，该事务横跨 start_run 全程；
          start_run 完整落库后才提交移库 → 成员保持启动时快照，
          运行中的移库不回溯改写成员。
        - 场景 3（提交落在成员插入**语句中**）：屏障会话以
          `LOCK TABLE ai_audit_run_questions IN SHARE MODE` 挡住成员
          INSERT…SELECT 本身（等待者的未授予锁用 blocked_table 绑定
          在成员表上、阻塞方绑定屏障会话），**两道边界题反向移库**并
          在该窗口内同一事务提交（93005 移出 BANK、93999 移入 BANK
          成为新上界）→ 成员集合必须精确等于**两个完整快照之一**
          （语句级快照原子性，任何混杂形态直接失败——第十二轮整改
          验收 §3 的多题收口），总数/上界从成员行派生并逐项相等。
        """

        with Session(self.engine) as db:
            self._seed_p4_bank(db)
            token_id = self._token(db)[1]

        pre_move = {QUESTION_IDS[0], QUESTION_IDS[1]}
        post_move = {QUESTION_IDS[0]}

        def members_of(run_id: int) -> tuple[set[int], int, int]:
            with self.engine.begin() as conn:
                ids = {
                    int(row[0])
                    for row in conn.execute(
                        text(
                            "SELECT question_id FROM ai_audit_run_questions"
                            " WHERE run_id = :r"
                        ),
                        {"r": run_id},
                    )
                }
                count, top = conn.execute(
                    text(
                        "SELECT snapshot_question_count, max_question_id"
                        " FROM ai_audit_runs WHERE id = :r"
                    ),
                    {"r": run_id},
                ).one()
            return ids, int(count), int(top)

        def assert_complete_snapshot(
            run_id: int, allowed_sets: set[frozenset[int]]
        ) -> set[int]:
            ids, count, top = members_of(run_id)
            self.assertIn(
                frozenset(ids), allowed_sets, "成员集合必须是一个完整快照"
            )
            self.assertEqual(count, len(ids), "冻结总数恒等于成员行数")
            self.assertEqual(top, max(ids), "上界恒等于成员行上界")
            return ids

        def restore_boundary_question() -> None:
            with self.engine.begin() as conn:
                conn.execute(
                    text("UPDATE questions SET bank_id = :b WHERE id = :q"),
                    {"b": BANK, "q": QUESTION_IDS[1]},
                )
                # 场景 3 会把 93999 移进 BANK，统一恢复回 OTHER_BANK。
                conn.execute(
                    text("UPDATE questions SET bank_id = :b WHERE id = :q"),
                    {"b": OTHER_BANK, "q": OTHER_BANK_QUESTION_ID},
                )

        def move_boundary_out(conn) -> None:
            conn.execute(
                text("UPDATE questions SET bank_id = :b WHERE id = :q"),
                {"b": OTHER_BANK, "q": QUESTION_IDS[1]},
            )

        # ---- 场景 1：移库提交在成员插入之前（ai_audit_runs 表锁屏障）----
        barrier = self.engine.connect()
        run_ids: dict = {}
        start_errors: list[BaseException] = []
        try:
            barrier.execute(text("LOCK TABLE ai_audit_runs IN SHARE MODE"))
            holder_pid = int(
                barrier.execute(text("SELECT pg_backend_pid()")).scalar_one()
            )

            def starter() -> None:
                try:
                    with Session(self.engine) as session:
                        run_ids["first"] = self._start(session, token_id)
                except BaseException as exc:  # noqa: BLE001 - 测试取证用
                    start_errors.append(exc)

            starter_t, _ = self._run_in_thread(starter)
            starter_t.start()
            self.assertIsNotNone(
                self._wait_for_blocked_session(expected_blocker_pid=holder_pid),
                "start_run 应阻塞在 ai_audit_runs 表锁上（阻塞方=屏障会话）",
            )
            move_boundary_out(barrier)
            barrier.commit()
            starter_t.join(timeout=30)
            self.assertFalse(starter_t.is_alive(), "start_run 线程不得卡死")
            self.assertEqual(start_errors, [], "start_run 线程不得有未预期异常")
            self.assertEqual(
                assert_complete_snapshot(run_ids["first"], {frozenset(post_move)}),
                post_move,
                "移库先提交：成员是移库后的完整快照（93005 已移出）",
            )
        finally:
            barrier.rollback()
            barrier.close()
        restore_boundary_question()

        # ---- 场景 2：移库提交在成员插入之后（并发事务横跨 start_run）----
        late = self.engine.connect()
        try:
            # 非成员题 93999 的行锁：证明该事务真实开启且与 start_run
            # 无锁冲突（成员 FK 只指向 ai_audit_runs）。
            late.execute(
                text("SELECT id FROM questions WHERE id = :q FOR UPDATE"),
                {"q": OTHER_BANK_QUESTION_ID},
            )
            late_pid = int(
                late.execute(text("SELECT pg_backend_pid()")).scalar_one()
            )
            # 状态探测必须用**另一条连接**（在 late 上查自己恒为 active）。
            with self.engine.connect() as probe:
                state = probe.execute(
                    text("SELECT state FROM pg_stat_activity WHERE pid = :p"),
                    {"p": late_pid},
                ).scalar_one()
            self.assertEqual(
                state, "idle in transaction", "屏障事务已开启并保持"
            )
            with Session(self.engine) as session:
                run_id2 = self._start(session, token_id)
            # start_run 已完整落库提交（members_of 读到提交行）后，
            # 同一屏障事务才执行移库并提交 —— 交错位置由顺序保证。
            move_boundary_out(late)
            late.commit()
            self.assertEqual(
                assert_complete_snapshot(run_id2, {frozenset(pre_move)}),
                pre_move,
                "移库后提交：成员保持启动时快照，移库不回溯改写成员",
            )
        finally:
            late.rollback()
            late.close()
        restore_boundary_question()

        # ---- 场景 3：移库提交落在成员 INSERT…SELECT 语句执行中 ----
        barrier2 = self.engine.connect()
        run_ids3: dict = {}
        start_errors3: list[BaseException] = []
        try:
            barrier2.execute(
                text("LOCK TABLE ai_audit_run_questions IN SHARE MODE")
            )
            holder2_pid = int(
                barrier2.execute(text("SELECT pg_backend_pid()")).scalar_one()
            )

            def starter3() -> None:
                try:
                    with Session(self.engine) as session:
                        run_ids3["mid"] = self._start(session, token_id)
                except BaseException as exc:  # noqa: BLE001 - 测试取证用
                    start_errors3.append(exc)

            starter3_t, _ = self._run_in_thread(starter3)
            starter3_t.start()
            # 等待者的未授予锁必须落在成员表上 + 阻塞方绑定屏障会话：
            # 证明交错点就在成员 INSERT…SELECT 本身（run 行已插入）。
            self.assertIsNotNone(
                self._wait_for_blocked_session(
                    expected_blocker_pid=holder2_pid,
                    blocked_table="ai_audit_run_questions",
                ),
                "start_run 应阻塞在成员表 INSERT 上（屏障会话持有 SHARE）",
            )
            # 第十二轮整改验收 §3 的收口建议：**两道边界题反向移库**且
            # 同一屏障事务内提交 —— 93005 移出 BANK、93999（id 更大，
            # 移入后成为新上界）移入 BANK。语句级快照取在这次提交之前
            # 或之后，成员必须精确等于两个完整快照之一；任何混杂形态
            # （如 {93001,93005,93999} 或 {93001}）都直接失败。
            barrier2.execute(
                text("UPDATE questions SET bank_id = :b WHERE id = :q"),
                {"b": OTHER_BANK, "q": QUESTION_IDS[1]},
            )
            barrier2.execute(
                text("UPDATE questions SET bank_id = :b WHERE id = :q"),
                {"b": BANK, "q": OTHER_BANK_QUESTION_ID},
            )
            barrier2.commit()
            starter3_t.join(timeout=30)
            self.assertFalse(starter3_t.is_alive(), "start_run 线程不得卡死")
            self.assertEqual(start_errors3, [], "start_run 线程不得有未预期异常")
            # 语句级快照：成员集合必然是两个完整快照之一（PG 在语句执行
            # 入口取快照，通常为移库前形态），绝不出现前后两态混杂。
            two_way_allowed = {
                frozenset(pre_move),
                frozenset({QUESTION_IDS[0], OTHER_BANK_QUESTION_ID}),
            }
            assert_complete_snapshot(run_ids3["mid"], two_way_allowed)
        finally:
            barrier2.rollback()
            barrier2.close()
        restore_boundary_question()


if __name__ == "__main__":
    unittest.main()
