"""P4：审计运行与候选暂存（§5.7/§5.8/§8/§9.1；AC-AI-21～27）。

SQLite 内存库车道：钉**边界与形状** —— 快照不扩大、两层同源校验、
幂等唯一键、惰性过期、确定性规则、scope 层级。真库车道的行为一致性
由 `test_ai_mcp_audit_live.py` 覆盖（唯一索引/事务语义在 PG 上复验）。
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from app.models.ai_audit import AiAuditRun, AiProposalItem
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.services import ai_audit, ai_mcp_tools
from app.services.ai_audit import (
    base_question_hash,
    rule_issues,
)
from app.services.ai_mcp_tools import ToolInputError
from sqlalchemy.orm import Session

from .fixtures import sqlite_session

BANK = 1
TOKEN = 1
OTHER_TOKEN = 2


def seed_ready(db: Session, *, questions: int = 2, status: str = "ready") -> None:
    """题库 BANK + ready 资料（版本 11，chunk 101/102）+ N 道题。"""

    db.add(QuestionBank(id=BANK, name="物理库", sort_order=0, is_default=False))
    if status != "none":
        from app.models.bank_source_version import BankSourceVersion
        from app.models.source_chunk import SourceChunk
        from app.models.source_document import SourceDocument, SourceDocumentVersion

        db.add(SourceDocument(id=1, title="物理资料"))
        db.add(
            SourceDocumentVersion(
                id=11, document_id=1, version_number=1, original_filename="a.pdf",
                storage_key="k11", sha256="h11", mime_type="application/pdf",
                byte_size=1, status=status,
            )
        )
        db.add(
            BankSourceVersion(bank_id=BANK, source_version_id=11, is_active=True, priority=0)
        )
        # Q125 夹具对齐：chunk 102 原是"电场强度与电势。"—— 与题目（牛顿
        # 第二定律）零词面重叠，在新引用相关性判据下属"明显无关"被拒；
        # 换成同域第二块原文（不含检索词"牛顿"，避免改变 search 用例的
        # 命中集合），保留"不同 chunk"的替换语义。
        for ordinal, content in (
            (0, "牛顿第二定律 F=ma。"),
            (1, "第二定律的另一种表述：合外力等于质量与加速度的乘积。"),
        ):
            db.add(
                SourceChunk(
                    id=101 + ordinal, source_version_id=11, ordinal=ordinal,
                    content=content, content_hash=f"c{ordinal}",
                    locator={"page": ordinal + 1}, char_count=len(content),
                )
            )
    for no in range(1, questions + 1):
        db.add(
            Question(
                id=no, bank_id=BANK, type="single",
                content=f"第 {no} 题：牛顿第二定律的公式是什么？",
                options={"A": "F=ma", "B": "E=mc^2"},
                answer="A",
            )
        )
    db.commit()


def run_id_of(db: Session, *, bank: int = BANK, token: int = TOKEN, **kw: object) -> int:
    return int(
        ai_audit.start_run(db, token_id=token, bank_id=bank, **kw)["run_id"]
    )


def fix_candidate(db: Session, run_id: int, question_id: int = 1) -> dict:
    """构造一个合法的 format_fix 候选（带当前题目基线哈希）。

    Q121 起无引用候选只能改非证据字段，故默认载荷是 tags（题干任何
    改写都要求 citation），保证本文件的"放行"用例仍然成立。
    """

    question = db.get(Question, question_id)
    return {
        "base_question_hash": base_question_hash(question),
        "after": {"tags": ["力学"]},
    }


class StartRunTests(unittest.TestCase):
    def test_snapshot_freezes_scope(self) -> None:
        """AC-AI-26 的本体：start 时冻结题目上界/资料版本/五态。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_id = run_id_of(db)
            view = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(view["max_question_id"], 2)
            self.assertEqual(view["source_version_ids"], [11])
            self.assertEqual(view["source_status"], "ready")
            self.assertTrue(view["capabilities"]["factual_audit"])

    def test_questions_added_after_start_are_out_of_run(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            db.add(
                Question(
                    id=2, bank_id=BANK, type="single", content="后录的题",
                    options={"A": "x"}, answer="A",
                )
            )
            db.commit()
            out = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0
            )
            self.assertEqual([i["question_id"] for i in out["items"]], [1])
            self.assertEqual(out["max_question_id"], 1)

    def test_resume_key_is_idempotent(self) -> None:
        with sqlite_session() as db:
            seed_ready(db)
            first = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, resume_key="agent-run-1"
            )
            replay = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, resume_key="agent-run-1"
            )
            self.assertEqual(first["run_id"], replay["run_id"])
            self.assertEqual(db.query(AiAuditRun).count(), 1)

    def test_other_tokens_run_is_not_found(self) -> None:
        """别人的 run / 不存在的 run 同一种结果，不给探测信号。"""

        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db, token=TOKEN)
            for stranger in (OTHER_TOKEN, None):
                with self.subTest(token=stranger):
                    with self.assertRaises(ToolInputError) as ctx:
                        ai_audit.audit_status(
                            db, run_id=run_id, token_id=stranger
                        )
                    self.assertEqual(ctx.exception.code, "RUN_NOT_FOUND")

    def test_unknown_bank_rejected(self) -> None:
        with sqlite_session() as db:
            with self.assertRaises(ToolInputError) as ctx:
                run_id_of(db, bank=999)
            self.assertEqual(ctx.exception.code, "BANK_NOT_FOUND")

    def test_stale_run_expires_lazily(self) -> None:
        """§5.7：running 7 天无活动 → 下一次访问转 expired。"""

        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            run = db.get(AiAuditRun, run_id)
            run.last_activity_at = datetime.now(timezone.utc) - timedelta(days=8)
            db.commit()
            view = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(view["status"], "expired")


class AuditPageTests(unittest.TestCase):
    def test_pagination_cursor_and_rule_issues(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=3)
            db.add(
                Question(
                    id=4, bank_id=BANK, type="single",
                    content="  空白开头结尾  ",
                    options={"A": "x", "B": "x"}, answer="C",
                )
            )
            db.commit()
            run_id = run_id_of(db)
            page1 = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0, limit=2
            )
            self.assertEqual([i["question_id"] for i in page1["items"]], [1, 2])
            self.assertEqual(page1["next_cursor"], 2)
            page2 = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=page1["next_cursor"]
            )
            ids = [i["question_id"] for i in page2["items"]]
            self.assertIn(4, ids)
            messy = next(i for i in page2["items"] if i["question_id"] == 4)
            codes = {issue["code"] for issue in messy["rule_issues"]}
            self.assertIn("WHITESPACE_EDGE", codes)
            self.assertIn("ANSWER_NOT_IN_OPTIONS", codes)
            self.assertIn("OPTION_DUPLICATED", codes)

    def test_base_hash_is_stable_and_sensitive(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0
            )
            hash_a = page["items"][0]["base_question_hash"]
            question = db.get(Question, 1)
            self.assertEqual(hash_a, base_question_hash(question))
            question.answer = "B"
            db.commit()
            self.assertNotEqual(hash_a, base_question_hash(question))


class ValidateSubmitTests(unittest.TestCase):
    def test_validate_and_submit_share_one_rule_set(self) -> None:
        """两层同源：validate 报的错误，submit 也逐项报；放行的能落库。"""

        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            result = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix", candidate=fix_candidate(db, run_id),
                citations=[],
            )
            self.assertTrue(result["can_submit"])
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="b1",
                items=[
                    {
                        "idempotency_key": "i1", "question_id": 1,
                        "kind": "format_fix",
                        "candidate": fix_candidate(db, run_id),
                        "citations": [],
                    }
                ],
            )
            self.assertEqual(batch["staged_count"], 1)

    def test_suspected_issue_has_no_payload(self) -> None:
        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            result = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="suspected_issue",
                candidate={"after": {"content": "x"}},
                citations=[],
            )
            codes = {e["code"] for e in result["errors"]}
            self.assertIn("PAYLOAD_NOT_ALLOWED", codes)

    def test_question_changed_blocks_stale_hash(self) -> None:
        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            candidate = fix_candidate(db, run_id)
            db.get(Question, 1).answer = "B"  # 读取之后题目被改
            db.commit()
            result = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix", candidate=candidate, citations=[],
            )
            self.assertEqual(result["errors"][0]["code"], "QUESTION_CHANGED")

    def test_citation_must_be_inside_run_snapshot(self) -> None:
        """引用校验以**运行快照**为准：快照外 chunk 一律拒绝
        （AC-AI-20 的机制面：原文内容改变不了工具可达范围）。"""

        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            # 快照只有版本 11：挂在**快照外版本**上的 chunk 一律拒绝。
            from app.models.source_chunk import SourceChunk
            from app.models.source_document import SourceDocumentVersion

            db.add(
                SourceDocumentVersion(
                    id=12, document_id=1, version_number=2, original_filename="b.pdf",
                    storage_key="k12", sha256="h12", mime_type="application/pdf",
                    byte_size=1, status="ready",
                )
            )
            db.add(
                SourceChunk(
                    id=201, source_version_id=12, ordinal=9,
                    content="运行启动后才出现的原文块。", content_hash="c201",
                    locator={"page": 9}, char_count=12,
                )
            )
            db.commit()
            result = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="factual_fix", candidate=fix_candidate(db, run_id),
                citations=[{"chunk_id": 201, "excerpt": "…"}],
            )
            self.assertEqual(result["errors"][0]["code"], "CITATION_OUT_OF_SNAPSHOT")

    def test_excerpt_must_verify_against_chunk_content(self) -> None:
        """Q110：提交侧摘录核实 —— 伪造/空摘录在 validate 与 submit 两层
        同源拒绝；服务端摘录裁剪的首尾省略号放行；内部省略号（跳过内容）
        拒绝。"""

        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)

            def validated(excerpt: str | None) -> dict:
                return ai_audit.validate_candidate(
                    db, run_id=run_id, token_id=TOKEN, question_id=1,
                    kind="format_fix", candidate=fix_candidate(db, run_id),
                    citations=[{"chunk_id": 101, "excerpt": excerpt}],
                )

            forged = validated("伪造摘录：正确答案是 B，原文明确否定牛顿第二定律。")
            self.assertFalse(forged["can_submit"])
            self.assertEqual(forged["errors"][0]["code"], "CITATION_EXCERPT_MISMATCH")

            empty = validated("  … ")
            self.assertFalse(empty["can_submit"])
            self.assertEqual(empty["errors"][0]["code"], "CITATION_EXCERPT_EMPTY")

            missing = validated(None)
            self.assertFalse(missing["can_submit"])
            self.assertEqual(missing["errors"][0]["code"], "CITATION_EXCERPT_EMPTY")

            # 服务端摘录裁剪产出：首尾省略号剥掉后仍是连续子串 → 放行。
            trimmed = validated("…牛顿第二定律 F=ma…")
            self.assertTrue(trimmed["can_submit"], trimmed["errors"])

            # 中间带省略号（跳过内容）→ 不是逐字连续片段 → 拒绝。
            internal = validated("牛顿…F=ma")
            self.assertFalse(internal["can_submit"])
            self.assertEqual(internal["errors"][0]["code"], "CITATION_EXCERPT_MISMATCH")

            # submit 与 validate 同源：伪造摘录整项报错、不落暂存区。
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="excerpt-bad",
                items=[{
                    "idempotency_key": "i-bad", "question_id": 1,
                    "kind": "format_fix", "candidate": fix_candidate(db, run_id),
                    "citations": [{"chunk_id": 101, "excerpt": "伪造摘录"}],
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"], "CITATION_EXCERPT_MISMATCH"
            )

    def test_none_bank_blocks_source_kinds_at_both_layers(self) -> None:
        """AC-AI-24：无原文时解析/事实/答案纠错在 validate 与 submit 两层都拒。"""

        with sqlite_session() as db:
            seed_ready(db, status="none")
            run_id = run_id_of(db)
            view = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertFalse(view["capabilities"]["generate_explanation"])
            for kind in (
                "factual_fix", "answer_fix",
                "generate_explanation", "revise_explanation",
            ):
                with self.subTest(kind=kind):
                    validated = ai_audit.validate_candidate(
                        db, run_id=run_id, token_id=TOKEN, question_id=1,
                        kind=kind, candidate=fix_candidate(db, run_id),
                        citations=[{"chunk_id": 101}],
                    )
                    codes = {e["code"] for e in validated["errors"]}
                    self.assertIn("SOURCE_UNAVAILABLE_FOR_KIND", codes)
                    batch = ai_audit.submit_proposals(
                        db, run_id=run_id, token_id=TOKEN,
                        idempotency_key=f"none-{kind}",
                        items=[
                            {
                                "idempotency_key": f"i-{kind}",
                                "question_id": 1, "kind": kind,
                                "candidate": fix_candidate(db, run_id),
                                "citations": [{"chunk_id": 101}],
                            }
                        ],
                    )
                    self.assertEqual(batch["staged_count"], 0)
                    self.assertEqual(
                        batch["results"][0]["errors"][0]["code"],
                        "SOURCE_UNAVAILABLE_FOR_KIND",
                    )

    def test_none_bank_allows_format_structural_language_and_suspected(self) -> None:
        """AC-AI-23：无原文仍能提交格式/结构候选和疑似问题。"""

        with sqlite_session() as db:
            seed_ready(db, status="none")
            run_id = run_id_of(db)
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="none-ok",
                items=[
                    {
                        "idempotency_key": "i-format", "question_id": 1,
                        "kind": "format_fix",
                        "candidate": fix_candidate(db, run_id), "citations": [],
                    },
                    {
                        "idempotency_key": "i-suspect", "question_id": 2,
                        "kind": "suspected_issue",
                        "summary": "疑似表述含混", "citations": [],
                    },
                ],
            )
            self.assertEqual(batch["staged_count"], 2)

    def test_risk_flags_block_batch_accept(self) -> None:
        """AC-AI-27：证据不足/资料冲突的候选不能批量接受。"""

        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="risky",
                items=[
                    {
                        "idempotency_key": "i-ins", "question_id": 1,
                        "kind": "format_fix",
                        "candidate": fix_candidate(db, run_id),
                        "citations": [],
                        "risk_flags": ["insufficient_evidence"],
                    }
                ],
            )
            self.assertEqual(batch["staged_count"], 1)
            item = db.query(AiProposalItem).one()
            self.assertIn("insufficient_evidence", item.risk_flags)
            validated = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix", candidate=fix_candidate(db, run_id),
                citations=[], risk_flags=["source_conflict"],
            )
            self.assertFalse(validated["can_batch_accept"])

    def test_mixed_batch_replay_is_faithful(self) -> None:
        """Q78：含 staged + rejected 的混合批次，同键重放逐项原样返回
        （rejected 的错误码也被持久化，而不是只还原 staged 行）。"""

        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            good = {
                "idempotency_key": "i-good", "question_id": 1,
                "kind": "format_fix",
                "candidate": fix_candidate(db, run_id), "citations": [],
            }
            bad = {
                "idempotency_key": "i-bad", "question_id": 999,
                "kind": "format_fix",
                "candidate": fix_candidate(db, run_id), "citations": [],
            }
            first = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="mix",
                items=[good, bad],
            )
            self.assertEqual(first["staged_count"], 1)
            self.assertEqual(first["results"][1]["status"], "rejected")
            self.assertEqual(
                first["results"][1]["errors"][0]["code"], "QUESTION_OUT_OF_RUN"
            )
            replay = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="mix",
                items=[good, bad],
            )
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["results"], first["results"])
            self.assertEqual(replay["staged_count"], 1)

    def test_batch_and_item_idempotency(self) -> None:
        """AC-AI-28：重复批次键原样重放；重复条目键不产生新行。"""

        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            item = {
                "idempotency_key": "i1", "question_id": 1, "kind": "format_fix",
                "candidate": fix_candidate(db, run_id), "citations": [],
            }
            first = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="b1",
                items=[item],
            )
            self.assertEqual(first["staged_count"], 1)
            replay = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="b1",
                items=[item],
            )
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["staged_count"], 1)
            second = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="b2",
                items=[item],
            )
            self.assertEqual(
                second["results"][0]["status"], "duplicate",
                "同条目键重放报 duplicate，不产生新行",
            )
            self.assertEqual(db.query(AiProposalItem).count(), 1)


class StatusFinishTests(unittest.TestCase):
    def test_status_counts_are_server_computed(self) -> None:
        """§10.2：统计由服务端重算，不信任 Agent 上报（AC-AI-25 的准确汇总）。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2, status="none")
            run_id = run_id_of(db)
            page = ai_audit.get_audit_page(db, run_id=run_id, token_id=TOKEN, cursor=0)
            # Q82：交付 ≠ 进度 —— 交付未确认前 checked 不计入。
            self.assertEqual(page["checked_so_far"], 0)
            confirmed = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=page["next_cursor"]
            )
            self.assertEqual(confirmed["checked_so_far"], 2)
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="b1",
                items=[
                    {
                        "idempotency_key": "i-suspect", "question_id": 1,
                        "kind": "suspected_issue", "citations": [],
                        "risk_flags": ["insufficient_evidence"],
                    }
                ],
            )
            status = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(status["checked_count"], 2)
            self.assertEqual(status["candidate_count"], 1)
            self.assertEqual(status["suspected_count"], 1)
            self.assertEqual(status["insufficient_evidence_count"], 1)
            self.assertEqual(status["explanations_skipped_source_unavailable"], 2)

    def test_status_counts_with_zero_one_and_multiple_flags(self) -> None:
        """Q75：0/1/多种风险标记组合的计数在统计路径上逐项正确
        （不再按 json 列 GROUP BY，SQLite 与 PostgreSQL 同一条代码路径）。"""

        with sqlite_session() as db:
            seed_ready(db, questions=3)
            run_id = run_id_of(db)
            ai_audit.get_audit_page(db, run_id=run_id, token_id=TOKEN, cursor=0)
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="flags",
                items=[
                    {
                        "idempotency_key": "f0", "question_id": 1,
                        "kind": "suspected_issue", "citations": [],
                    },
                    {
                        "idempotency_key": "f1", "question_id": 2,
                        "kind": "suspected_issue", "citations": [],
                        "risk_flags": ["insufficient_evidence"],
                    },
                    {
                        "idempotency_key": "f2", "question_id": 3,
                        "kind": "suspected_issue", "citations": [],
                        "risk_flags": ["insufficient_evidence", "source_conflict"],
                    },
                ],
            )
            status = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(status["candidate_count"], 3)
            self.assertEqual(status["suspected_count"], 3)
            self.assertEqual(status["insufficient_evidence_count"], 2)
            self.assertEqual(status["source_conflict_count"], 1)
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN,
                cursor=status["cursor"], partial=True,
            )
            self.assertEqual(done["candidate_count"], 3)
            self.assertEqual(done["insufficient_evidence_count"], 2)

    def test_none_and_processing_are_distinguishable(self) -> None:
        """AC-AI-25：none 与 processing/failed/stale 在 run 快照里可区分。"""

        for status, expected in (
            ("none", "none"),
            ("extracting", "processing"),
            ("failed", "failed"),
            ("stale", "stale"),
        ):
            with self.subTest(status=status), sqlite_session() as db:
                seed_ready(db, questions=1, status=status)
                run_id = run_id_of(db)
                view = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
                self.assertEqual(view["source_status"], expected)

    def test_finish_requires_server_cursor_and_full_read(self) -> None:
        """Q77：finish 只接受服务端游标；没读完整快照必须显式 partial。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_id = run_id_of(db)
            # 未读页就报上界游标：服务端游标还在 0，直接 INVALID_CURSOR。
            with self.assertRaises(ToolInputError) as ctx:
                ai_audit.finish_run(
                    db, run_id=run_id, token_id=TOKEN, cursor=1
                )
            self.assertEqual(ctx.exception.code, "INVALID_CURSOR")
            # 显式 partial（从游标 0 提前结束）是允许的。
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN, cursor=0, partial=True,
                summary={"note": "提前结束"},
            )
            self.assertTrue(done["is_partial"])
            # Q133：summary 原样保存并回显（此前只落库不回显）。
            self.assertEqual(done["summary"], {"note": "提前结束"})
            status_after = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(status_after["summary"], {"note": "提前结束"})
            self.assertEqual(done["checked_count"], 0)
            with self.assertRaises(ToolInputError) as ctx2:
                ai_audit.submit_proposals(
                    db, run_id=run_id, token_id=TOKEN, idempotency_key="late",
                    items=[
                        {
                            "idempotency_key": "late-1", "question_id": 1,
                            "kind": "format_fix",
                            "candidate": fix_candidate(db, run_id),
                            "citations": [],
                        }
                    ],
                )
            self.assertEqual(ctx2.exception.code, "RUN_CLOSED")

    def test_finish_completes_only_after_full_page_read(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_id = run_id_of(db)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0
            )
            # Q82：checked_so_far 是确认制进度 —— 交付未确认前为 0。
            self.assertEqual(page["checked_so_far"], 0)
            self.assertEqual(page["snapshot_question_count"], 2)
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN, cursor=page["next_cursor"]
            )
            self.assertFalse(done["is_partial"])
            self.assertEqual(done["checked_count"], 2)

    def test_redelivery_after_response_loss_is_idempotent(self) -> None:
        """Q82：提交成功但响应丢失（客户端手里只剩已确认游标）时，
        重传旧游标幂等重取**同一页**，进度不动 —— 不再 INVALID_CURSOR、
        也不会从新游标续跑跳过该页。"""

        with sqlite_session() as db:
            seed_ready(db, questions=3)
            run_id = run_id_of(db)
            page1 = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0, limit=2
            )
            self.assertEqual([i["question_id"] for i in page1["items"]], [1, 2])
            # —— 模拟 page1 响应在网络上丢失：客户端重传已知游标 0 ——
            retry = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0, limit=2
            )
            self.assertTrue(retry["redelivered"])
            self.assertEqual(retry["items"], page1["items"])
            self.assertEqual(retry["next_cursor"], page1["next_cursor"])
            self.assertEqual(retry["checked_so_far"], 0, "重取不推进进度")
            # 重取之后正常确认 + 取下一页，链路继续。
            page2 = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=page1["next_cursor"]
            )
            self.assertFalse(page2["redelivered"])
            self.assertEqual([i["question_id"] for i in page2["items"]], [3])
            status = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(status["checked_count"], 2, "只有确认过的页计入进度")
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN,
                cursor=page2["next_cursor"], partial=True,
            )
            self.assertTrue(done["is_partial"])

    def test_jump_ahead_still_rejected_under_confirm_cursor(self) -> None:
        """Q82 之后跳页仍被拒：既不是已确认游标也不是已交付游标。"""

        with sqlite_session() as db:
            seed_ready(db, questions=3)
            run_id = run_id_of(db)
            page1 = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0, limit=1
            )
            with self.assertRaises(ToolInputError) as ctx:
                ai_audit.get_audit_page(
                    db, run_id=run_id, token_id=TOKEN, cursor=3
                )
            self.assertEqual(ctx.exception.code, "INVALID_CURSOR")
            self.assertEqual(page1["next_cursor"], 1)

    def test_finish_replay_after_response_loss(self) -> None:
        """Q82：finish 响应丢失后同游标重试幂等返回原终态（replayed=true），
        与批次重放同一语义；换游标仍然 RUN_CLOSED。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_id = run_id_of(db)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0
            )
            first = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN, cursor=page["next_cursor"]
            )
            self.assertFalse(first["replayed"])
            replay = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN, cursor=page["next_cursor"]
            )
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["status"], "completed")
            self.assertEqual(replay["checked_count"], first["checked_count"])
            with self.assertRaises(ToolInputError) as ctx:
                ai_audit.finish_run(
                    db, run_id=run_id, token_id=TOKEN, cursor=0, partial=True
                )
            self.assertEqual(ctx.exception.code, "RUN_CLOSED")

    def test_missing_questions_disclosed_not_silent(self) -> None:
        """Q87：运行中删除/移库不静默缩小分母 —— 快照总数冻结，
        消失的题目以 missing_question_count 单独披露，收尾按
        现存未读数判完整性。"""

        with sqlite_session() as db:
            seed_ready(db, questions=3)
            db.add(QuestionBank(id=2, name="别的库", sort_order=1, is_default=False))
            db.commit()
            run_id = run_id_of(db)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0
            )
            self.assertEqual(page["snapshot_question_count"], 3)
            # 运行中：1 题被删除、1 题被移出题库（都不再属于快照范围）。
            db.get(Question, 2).bank_id = 2
            db.delete(db.get(Question, 3))
            db.commit()
            status = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(
                status["snapshot_question_count"], 3,
                "分母冻结在启动时，不随删除/移库缩水",
            )
            self.assertEqual(status["missing_question_count"], 2)
            self.assertEqual(
                status["remaining_question_count"], 1,
                "现存题目已交付但未确认，remaining 按确认点算（Q82）",
            )
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN, cursor=page["next_cursor"]
            )
            self.assertFalse(done["is_partial"], "现存未读为 0 即完整，消失单独披露")
            self.assertEqual(done["missing_question_count"], 2)
            self.assertEqual(done["checked_count"], 1)

    def test_cursor_is_server_side_monotonic(self) -> None:
        """Q77/Q82：跳页直取未读位置被拒；传已确认游标且无未确认交付时
        正常续读；倒退越过确认点（读已确认过的旧位置）被拒。"""

        with sqlite_session() as db:
            seed_ready(db, questions=3)
            run_id = run_id_of(db)
            page1 = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0, limit=1
            )
            self.assertEqual(page1["next_cursor"], 1)
            # 跳到未读过的位置：拒。
            with self.assertRaises(ToolInputError) as ctx:
                ai_audit.get_audit_page(
                    db, run_id=run_id, token_id=TOKEN, cursor=3
                )
            self.assertEqual(ctx.exception.code, "INVALID_CURSOR")
            # 确认 page1（回传 next_cursor）+ 取下一页。
            page2 = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=page1["next_cursor"]
            )
            self.assertEqual([i["question_id"] for i in page2["items"]], [2, 3])
            # page2 交付后，倒退回起点 0（既不是已确认边界 1 也不是已交付
            # 边界 3）：拒；而重传 1 属于 page2 的"响应丢失重取"，是合法的。
            with self.assertRaises(ToolInputError) as ctx2:
                ai_audit.get_audit_page(
                    db, run_id=run_id, token_id=TOKEN, cursor=0
                )
            self.assertEqual(ctx2.exception.code, "INVALID_CURSOR")
            redelivered = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=page1["next_cursor"]
            )
            self.assertTrue(redelivered["redelivered"])
            self.assertEqual(
                [i["question_id"] for i in redelivered["items"]], [2, 3]
            )

    def test_move_in_low_id_never_enters_run(self) -> None:
        """Q91：冻结总数也冻结成员 —— 运行中移入的低 ID 题目不在成员
        快照里，永远进不了旧 run 的分页与计数。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            db.add(
                Question(id=3, bank_id=BANK, type="single",
                         content="空洞后的题", options={"A": "x"}, answer="A")
            )
            db.add(QuestionBank(id=2, name="别的库", sort_order=1, is_default=False))
            db.flush()
            db.add(
                Question(id=2, bank_id=2, type="single",
                         content="别的库的题", options={"A": "x"}, answer="A")
            )
            db.commit()
            run_id = run_id_of(db)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0
            )
            self.assertEqual(
                sorted(i["question_id"] for i in page["items"]), [1, 3]
            )
            # 运行中：低 ID 题目移入题库（成员快照不含它）。
            db.get(Question, 2).bank_id = BANK
            db.commit()
            status = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(status["snapshot_question_count"], 2)
            self.assertEqual(status["missing_question_count"], 0)
            # 重取未确认页：只有成员快照内的现存题目，移入的 id=2 不出现。
            again = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0
            )
            self.assertTrue(again["redelivered"])
            self.assertEqual(
                sorted(i["question_id"] for i in again["items"]), [1, 3]
            )
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN, cursor=page["next_cursor"]
            )
            self.assertFalse(done["is_partial"])
            self.assertEqual(done["checked_count"], 2, "移入题不计入已读")

    def test_move_out_and_move_in_together(self) -> None:
        """Q91：移出与移入同时发生、总数看似不变 —— 成员快照下
        missing 只反映真正的移出成员，移入者不可见。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            db.add(
                Question(id=3, bank_id=BANK, type="single",
                         content="空洞后的题", options={"A": "x"}, answer="A")
            )
            db.add(QuestionBank(id=2, name="别的库", sort_order=1, is_default=False))
            db.flush()
            db.add(
                Question(id=2, bank_id=2, type="single",
                         content="别的库的题", options={"A": "x"}, answer="A")
            )
            db.commit()
            run_id = run_id_of(db)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0
            )
            self.assertEqual(
                sorted(i["question_id"] for i in page["items"]), [1, 3]
            )
            # 成员 3 移出、外部低 ID 2 移入：bank 内现存题目数不变。
            db.get(Question, 3).bank_id = 2
            db.get(Question, 2).bank_id = BANK
            db.commit()
            status = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(
                status["snapshot_question_count"], 2, "分母冻结"
            )
            self.assertEqual(
                status["missing_question_count"], 1, "只有移出的成员算消失"
            )
            self.assertEqual(status["remaining_question_count"], 1, "只剩成员 1")
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN, cursor=page["next_cursor"]
            )
            self.assertFalse(done["is_partial"])
            self.assertEqual(done["missing_question_count"], 1)
            self.assertEqual(done["checked_count"], 1, "移入题从未计数")

    def test_partial_must_be_strict_bool(self) -> None:
        """Q77：`bool("false")` 是 True —— 字符串/数字一律 INVALID_INPUT。"""

        for bad in ("false", "true", 1, 0):
            with self.subTest(partial=bad), sqlite_session() as db:
                seed_ready(db, questions=1)
                run_id = run_id_of(db)
                with self.assertRaises(ToolInputError) as ctx:
                    ai_audit.finish_run(
                        db, run_id=run_id, token_id=TOKEN, cursor=0, partial=bad
                    )
                self.assertEqual(ctx.exception.code, "INVALID_INPUT")

    def test_sparse_question_ids_are_counted_not_max_id(self) -> None:
        """Q77：题目 ID 有空洞、题库只占全局序列一部分时，
        checked/快照统计仍是真实题目数，而不是最大 ID。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1, status="none")
            # 题库 1 只有 id=1 与 id=5（空洞 2~4）；题库 2 占据 id=9。
            db.add(Question(id=5, bank_id=BANK, type="single",
                            content="空洞后的题", options={"A": "x"}, answer="A"))
            db.add(QuestionBank(id=2, name="别的库", sort_order=1, is_default=False))
            db.flush()
            db.add(Question(id=9, bank_id=2, type="single",
                            content="别库的题", options={"A": "x"}, answer="A"))
            db.commit()
            run_id = run_id_of(db)
            status = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(status["max_question_id"], 5)
            self.assertEqual(status["snapshot_question_count"], 2)
            self.assertEqual(status["checked_count"], 0)
            self.assertEqual(status["explanations_skipped_source_unavailable"], 2)
            page1 = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0, limit=1
            )
            self.assertEqual([i["question_id"] for i in page1["items"]], [1])
            # Q82：交付未确认前 checked 为 0；确认后再取下一页。
            self.assertEqual(page1["checked_so_far"], 0)
            page2 = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=page1["next_cursor"]
            )
            self.assertEqual(page2["checked_so_far"], 1)
            self.assertEqual([i["question_id"] for i in page2["items"]], [5])
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN, cursor=page2["next_cursor"]
            )
            self.assertEqual(done["checked_count"], 2)
            self.assertFalse(done["is_partial"])

    def test_closed_run_stays_readable_without_rewind(self) -> None:
        """§5.7：结束的运行只读保留 —— 状态/统计仍可查；
        Q88 之后取页被终态门控直接拒绝（RUN_CLOSED）。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0
            )
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN, cursor=page["next_cursor"]
            )
            self.assertEqual(done["status"], "completed")
            with self.assertRaises(ToolInputError) as ctx:
                ai_audit.get_audit_page(
                    db, run_id=run_id, token_id=TOKEN, cursor=0
                )
            self.assertEqual(ctx.exception.code, "RUN_CLOSED")
            status = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(status["status"], "completed")
            self.assertEqual(status["checked_count"], 1)

    def test_terminal_run_page_gated_and_finish_replay_stable(self) -> None:
        """Q88：部分收尾后 run 已 completed，再取页被 RUN_CLOSED 拒绝，
        游标与活动时间不再被改写；过期运行同样拒绝；
        已完成运行的同游标 finish 重放结果保持稳定。"""

        with sqlite_session() as db:
            seed_ready(db, questions=3)
            run_id = run_id_of(db)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0, limit=2
            )
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN,
                cursor=page["next_cursor"], partial=True,
            )
            self.assertTrue(done["is_partial"])
            # 部分收尾后再取页：终态门控拒绝，游标不被推进。
            with self.assertRaises(ToolInputError) as ctx:
                ai_audit.get_audit_page(
                    db, run_id=run_id, token_id=TOKEN, cursor=page["next_cursor"]
                )
            self.assertEqual(ctx.exception.code, "RUN_CLOSED")
            run = db.get(AiAuditRun, run_id)
            self.assertEqual(int(run.cursor_question_id), page["next_cursor"])
            self.assertEqual(int(run.confirmed_cursor_question_id), page["next_cursor"])
            # finish 重放结果稳定：同游标重试仍是原终态（replayed=true）。
            replay = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN,
                cursor=page["next_cursor"], partial=True,
            )
            self.assertTrue(replay["replayed"])
            self.assertEqual(replay["status"], "completed")
            self.assertTrue(replay["is_partial"])

    def test_expired_run_page_gated(self) -> None:
        """Q88：过期是惰性转换 —— 转成 expired 后取页被 RUN_CLOSED 拒绝，
        「只读保留」不被取页的游标写入突破。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            run = db.get(AiAuditRun, run_id)
            run.last_activity_at = datetime.now(timezone.utc) - timedelta(days=8)
            db.commit()
            with self.assertRaises(ToolInputError) as ctx:
                ai_audit.get_audit_page(
                    db, run_id=run_id, token_id=TOKEN, cursor=0
                )
            self.assertEqual(ctx.exception.code, "RUN_CLOSED")
            self.assertEqual(
                ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)["status"],
                "expired",
            )

    def test_failed_finish_keeps_cursors_unchanged(self) -> None:
        """Q90：AUDIT_INCOMPLETE 抛出前不做任何状态赋值 —— 失败收尾后
        两个游标与 status 都保持原值，后续正常收尾不被破坏。"""

        with sqlite_session() as db:
            seed_ready(db, questions=3)
            run_id = run_id_of(db)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0, limit=1
            )
            with self.assertRaises(ToolInputError) as ctx:
                ai_audit.finish_run(
                    db, run_id=run_id, token_id=TOKEN,
                    cursor=page["next_cursor"],
                )
            self.assertEqual(ctx.exception.code, "AUDIT_INCOMPLETE")
            db.expire_all()
            run = db.get(AiAuditRun, run_id)
            self.assertEqual(int(run.confirmed_cursor_question_id), 0)
            self.assertEqual(int(run.cursor_question_id), page["next_cursor"])
            self.assertEqual(run.status, "running")
            # 游标未被失败收尾破坏：之后正常收尾成功且计数正确。
            ok = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN,
                cursor=page["next_cursor"], partial=True,
            )
            self.assertTrue(ok["is_partial"])
            self.assertEqual(ok["checked_count"], 1)


class RuleIssueTests(unittest.TestCase):
    def _question(self, **kw: object) -> Question:
        defaults: dict = {
            "id": 1, "bank_id": 1, "type": "single",
            "content": "题干", "options": {"A": "F=ma", "B": "E=mc^2"},
            "answer": "A",
        }
        defaults.update(kw)
        return Question(**defaults)

    def test_whitespace_and_punctuation(self) -> None:
        issues = rule_issues(
            self._question(content="题干  。\n\n\n第二行\t更多  ")
        )
        codes = {i.code for i in issues}
        self.assertIn("WHITESPACE_EDGE", codes)
        self.assertIn("SPACE_BEFORE_PUNCT", codes)
        self.assertIn("CONSECUTIVE_SPACES", codes)
        self.assertIn("ABNORMAL_BLANK_LINES", codes)

    def test_code_fence_is_untouched(self) -> None:
        """§9.1：不得无差别折叠代码块 —— 围栏内的空白/标点不报。"""

        issues = rule_issues(
            self._question(content="看代码：\n```\nx  =  1 ！\n```\n完毕。")
        )
        self.assertEqual([i.code for i in issues if i.field.startswith("content")], [])

    def test_option_and_answer_checks(self) -> None:
        issues = rule_issues(
            self._question(
                options={"A": "相同", "B": "相同", "": "空选项"}, answer="C"
            )
        )
        codes = {i.code for i in issues}
        self.assertIn("OPTION_EMPTY", codes)
        self.assertIn("OPTION_DUPLICATED", codes)
        self.assertIn("ANSWER_NOT_IN_OPTIONS", codes)

    def test_multiple_and_judge(self) -> None:
        multiple = rule_issues(
            self._question(type="multiple", answer="AAB")
        )
        self.assertIn("ANSWER_DUPLICATED", {i.code for i in multiple})
        judge = rule_issues(self._question(type="judge", answer="不知道"))
        self.assertIn("JUDGE_ANSWER_INVALID", {i.code for i in judge})

    def test_issue_carries_suggestion(self) -> None:
        issues = rule_issues(self._question(content="  有空白  "))
        edge = next(i for i in issues if i.code == "WHITESPACE_EDGE")
        self.assertEqual(edge.suggestion, "有空白")

    # ------------------------------------------------ Q124：options 双形态

    def test_list_options_complete_reports_nothing(self) -> None:
        """Q124 正例：现网 list 形态（选项文本数组）的齐全选择题不再恒报
        OPTIONS_EMPTY —— 答案按现网写入口径（answers.py）是选项文本，
        字母键答案（AI 内部契约）与 multiple 的 JSON 数组答案同样放行。"""

        self.assertEqual(
            rule_issues(
                self._question(
                    content="中国的首都是哪里？",
                    options=["北京", "上海", "广州", "深圳"],
                    answer="北京",
                )
            ),
            [],
        )
        self.assertEqual(
            rule_issues(self._question(options=["北京", "上海"], answer="A")),
            [],
        )
        self.assertEqual(
            rule_issues(
                self._question(
                    type="multiple",
                    content="哪些是直辖市？",
                    options=["北京", "上海"],
                    answer='["北京","上海"]',
                )
            ),
            [],
        )

    def test_list_options_empty_item_reports_option_empty_at_letter(self) -> None:
        """Q124 反例：list 形态的空选项按下标映射的字母键定位（0→A、
        1→B…），复用既有 OPTION_EMPTY/空白检查语义；dict 形态的既有
        用例（test_option_and_answer_checks）继续覆盖回归不退化。"""

        issues = rule_issues(
            self._question(
                content="题干", options=["北京", "", "广州", "深圳"], answer="北京"
            )
        )
        empty = [i for i in issues if i.code == "OPTION_EMPTY"]
        self.assertEqual(
            [(i.field, i.message) for i in empty],
            [("options.B", "选项内容为空")],
        )
        # 空白选项文本（非空字符串）按字母键字段定位报既有 WHITESPACE_EDGE。
        issues = rule_issues(
            self._question(content="题干", options=[" 北京 ", "上海"], answer="北京")
        )
        self.assertIn(
            ("WHITESPACE_EDGE", "options.A"),
            [(i.code, i.field) for i in issues],
        )

    def test_list_options_duplicate_value_still_reports(self) -> None:
        """list 形态复用既有「选项内容重复」语义（反例：不因形态切换漏报）。"""

        issues = rule_issues(
            self._question(content="题干", options=["相同", "相同"], answer="A")
        )
        self.assertIn("OPTION_DUPLICATED", {i.code for i in issues})

    def test_numeric_unit_space_is_deliberately_not_flagged(self) -> None:
        """Q124 同批登记的覆盖缺口：数值与单位间的单空格（100 ℃）**有意
        不判为问题** —— 中文语境内数字与单位/汉字之间的空格是常见合法
        排版，机械化规则区分不了「100 ℃」与「第 1 题」「3 个学生」，新增
        SPACE 类规则会把误报面重新扩大（正是 Q124 的教训）。该场景由
        Agent 自检与管理员人工复核兜底；本用例钉住现状，未来若收紧应作为
        显式决策同步修改用例与文档。"""

        issues = rule_issues(
            self._question(
                type="fill",
                content="标准大气压下水的沸点是 100 ℃，密度 1 g/cm³。",
                options=None,
                answer="100 ℃",
            )
        )
        self.assertEqual(
            [i for i in issues if i.field == "content"], [],
            "数值与单位间的单空格不在确定性规则覆盖范围（Q124 整改决策）",
        )


class ToolLayerTests(unittest.TestCase):
    def test_tools_expose_run_scoped_search(self) -> None:
        """P4 收紧后的工具签名：search/read 走 run_id。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            out = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=run_id, token_id=TOKEN, query="牛顿", mode="keyword"
            )
            self.assertEqual(
                [h["chunk_id"] for h in out["results"]], [101]
            )

    def test_search_scopes_snapshot_before_ranking(self) -> None:
        """Q76：快照在候选检索与排名前生效 —— 运行启动后新绑定的资料
        即使得分更高也不占 top_k 名额，旧快照资料的命中不会被挤出。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            # 运行启动后才出现的版本 12：命中词更多，本应排第一。
            from app.models.source_chunk import SourceChunk
            from app.models.source_document import SourceDocumentVersion

            db.add(
                SourceDocumentVersion(
                    id=12, document_id=1, version_number=2, original_filename="b.pdf",
                    storage_key="k12", sha256="h12", mime_type="application/pdf",
                    byte_size=1, status="ready",
                )
            )
            db.add(
                SourceChunk(
                    id=201, source_version_id=12, ordinal=0,
                    content="牛顿与电场", content_hash="c201",
                    locator={"page": 1}, char_count=5,
                )
            )
            db.commit()
            out = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=run_id, token_id=TOKEN,
                query="牛顿 电场", mode="keyword", top_k=1,
            )
            self.assertEqual(len(out["results"]), 1)
            hit = out["results"][0]
            self.assertEqual(hit["chunk_id"], 101, "top_k=1 给的是快照内最靠前的命中")
            self.assertEqual(hit["source_version_id"], 11)

    def test_deactivated_source_keeps_run_access_consistently(self) -> None:
        """Q76：停用资料只影响新运行 —— 已启动运行的 search 与 read
        都按快照继续可用（两工具语义一致）；新开运行两者都不可用。"""

        from app.models.bank_source_version import BankSourceVersion

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            binding = db.query(BankSourceVersion).one()
            binding.is_active = False
            db.commit()

            old_search = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=run_id, token_id=TOKEN, query="牛顿", mode="keyword"
            )
            self.assertNotIn("unavailable", old_search)
            self.assertEqual(
                [h["chunk_id"] for h in old_search["results"]], [101]
            )
            old_read = ai_mcp_tools.read_source_chunks(
                db, run_id=run_id, token_id=TOKEN, chunk_ids=[101]
            )
            self.assertEqual(old_read["out_of_scope_chunk_ids"], [])
            self.assertEqual(len(old_read["chunks"]), 1)

            new_run = run_id_of(db)
            self.assertEqual(
                ai_audit.audit_status(db, run_id=new_run, token_id=TOKEN)[
                    "source_version_ids"
                ],
                [],
            )
            new_search = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=new_run, token_id=TOKEN, query="牛顿", mode="keyword"
            )
            self.assertEqual(new_search["results"], [])
            self.assertIn("unavailable", new_search)
            new_read = ai_mcp_tools.read_source_chunks(
                db, run_id=new_run, token_id=TOKEN, chunk_ids=[101]
            )
            self.assertEqual(new_read["chunks"], [])
            self.assertIn("unavailable", new_read)


class AfterPayloadTests(unittest.TestCase):
    """Q79：candidate.after 白名单 + 应用后复检；before 由服务端构造。"""

    def test_unknown_field_rejected_at_both_layers(self) -> None:
        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            candidate = {**fix_candidate(db, run_id), "after": {"content": "新题干", "type": "judge"}}
            validated = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix", candidate=candidate, citations=[],
            )
            codes = {e["code"] for e in validated["errors"]}
            self.assertIn("AFTER_UNKNOWN_FIELD", codes)
            self.assertFalse(validated["can_submit"])
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="unknown",
                items=[
                    {
                        "idempotency_key": "u1", "question_id": 1,
                        "kind": "format_fix", "candidate": candidate,
                        "citations": [],
                    }
                ],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"], "AFTER_UNKNOWN_FIELD"
            )

    def test_after_field_type_is_checked(self) -> None:
        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            result = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix",
                candidate={**fix_candidate(db, run_id), "after": {"content": 123}},
                citations=[],
            )
            self.assertIn(
                "AFTER_FIELD_TYPE_INVALID", {e["code"] for e in result["errors"]}
            )

    def test_after_introducing_empty_content_is_rejected(self) -> None:
        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            for bad_after in (
                {"content": ""},
                {"answer": "Z"},
                {"answer": ""},
            ):
                with self.subTest(after=bad_after):
                    result = ai_audit.validate_candidate(
                        db, run_id=run_id, token_id=TOKEN, question_id=1,
                        kind="format_fix",
                        candidate={**fix_candidate(db, run_id), "after": bad_after},
                        citations=[],
                    )
                    codes = {e["code"] for e in result["errors"]}
                    self.assertIn("AFTER_RULE_VIOLATION", codes)
                    self.assertFalse(result["can_submit"])
                    self.assertFalse(result["can_batch_accept"])

    def test_preexisting_issue_in_after_is_warning_not_error(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            db.get(Question, 1).content = "  原题就有首尾空白  "
            db.commit()
            run_id = run_id_of(db)
            result = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="language_fix",
                candidate={
                    "base_question_hash": base_question_hash(db.get(Question, 1)),
                    "after": {"explanation": "补充解析。"},
                },
                # Q115：改写解析属证据变更 —— 携带引用才是合法候选，
                # 本用例继续验证"after 没修掉的原有问题只是警告"。
                citations=[{"chunk_id": 101, "excerpt": "牛顿第二定律 F=ma。"}],
            )
            self.assertEqual(result["errors"], [])
            self.assertTrue(result["can_submit"])
            self.assertIn(
                "AFTER_PREEXISTING_ISSUE", {w["code"] for w in result["warnings"]}
            )

    def test_after_nested_structure_is_checked(self) -> None:
        """Q85：顶层类型对但嵌套值错（对象选项值/混合类型标签）被拒，
        合法的字符串选项值与字符串标签放行 —— validate 与 submit 同源。"""

        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            for bad_after in (
                {"options": {"A": {"nested": "x"}}},
                {"options": {"A": ["列表选项"]}},
                {"tags": [1, "x"]},
                {"tags": ["力学", None]},
            ):
                with self.subTest(after=bad_after):
                    result = ai_audit.validate_candidate(
                        db, run_id=run_id, token_id=TOKEN, question_id=1,
                        kind="format_fix",
                        candidate={**fix_candidate(db, run_id), "after": bad_after},
                        citations=[],
                    )
                    codes = {e["code"] for e in result["errors"]}
                    self.assertIn("AFTER_FIELD_STRUCTURE_INVALID", codes)
                    self.assertFalse(result["can_submit"])
                    self.assertFalse(result["can_batch_accept"])
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="nested",
                items=[
                    {
                        "idempotency_key": "n1", "question_id": 1,
                        "kind": "format_fix",
                        "candidate": {
                            **fix_candidate(db, run_id),
                            "after": {"options": {"A": {"nested": "x"}}},
                        },
                        "citations": [],
                    }
                ],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"],
                "AFTER_FIELD_STRUCTURE_INVALID",
            )
            # 合法值放行：字符串选项值 + 字符串标签。
            ok = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix",
                candidate={
                    **fix_candidate(db, run_id),
                    "after": {"options": {"A": "F=ma", "B": "E=mc^2"},
                              "tags": ["力学", "公式"]},
                },
                citations=[],
            )
            self.assertEqual(ok["errors"], [])
            self.assertTrue(ok["can_submit"])

    def test_before_snapshot_is_server_built(self) -> None:
        """客户端伪造的 candidate.before 被忽略；落库的 before 快照
        由服务端从当前题目构造，且带当前基线哈希。"""

        with sqlite_session() as db:
            seed_ready(db)
            run_id = run_id_of(db)
            question = db.get(Question, 1)
            current_hash = base_question_hash(question)
            candidate = {
                "base_question_hash": current_hash,
                # Q121：无引用候选只能改 tags（题干任何改写都要求 citation）。
                "after": {"tags": ["力学"]},
                "before": {"content": "完全伪造的原题"},
            }
            validated = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix", candidate=candidate, citations=[],
            )
            self.assertEqual(
                validated["normalized"]["before_snapshot"]["content"],
                question.content,
            )
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="before",
                items=[
                    {
                        "idempotency_key": "b1", "question_id": 1,
                        "kind": "format_fix", "candidate": candidate,
                        "citations": [],
                    }
                ],
            )
            item = db.query(AiProposalItem).one()
            self.assertEqual(item.before_snapshot["content"], question.content)
            self.assertEqual(item.before_snapshot["answer"], question.answer)
            self.assertEqual(
                item.before_snapshot["base_question_hash"], current_hash
            )
            self.assertNotEqual(item.before_snapshot["content"], "完全伪造的原题")


class SingleAnswerSeparatorRegressionTests(unittest.TestCase):
    """Q152：单选答案整串原文匹配优先，含 ，/、/, 的选项文本不得误报。"""

    def _q(self, **kw: object) -> Question:
        defaults: dict = {
            "id": 1, "bank_id": 1, "type": "single", "content": "题干",
            "options": ["北京，上海", "广州", "深圳"], "answer": "北京，上海",
        }
        defaults.update(kw)
        return Question(**defaults)

    def _codes(self, question: Question) -> set[str]:
        return {issue.code for issue in rule_issues(question)}

    def test_fullwidth_comma_option_not_flagged(self) -> None:
        self.assertNotIn("ANSWER_NOT_IN_OPTIONS", self._codes(self._q()))

    def test_ideographic_comma_option_not_flagged(self) -> None:
        issues = self._codes(self._q(options=["甲、乙、丙", "丁", "戊"], answer="甲、乙、丙"))
        self.assertNotIn("ANSWER_NOT_IN_OPTIONS", issues)

    def test_ascii_comma_option_not_flagged(self) -> None:
        issues = self._codes(self._q(options=["a,b", "c", "d"], answer="a,b"))
        self.assertNotIn("ANSWER_NOT_IN_OPTIONS", issues)

    def test_truly_invalid_answer_still_flagged(self) -> None:
        issues = self._codes(self._q(options=["北京", "上海"], answer="广州"))
        self.assertIn("ANSWER_NOT_IN_OPTIONS", issues)

    def test_multiple_unchanged(self) -> None:
        issues = self._codes(self._q(type="multiple", options=["甲", "乙", "丙"], answer='["甲","乙"]'))
        self.assertNotIn("ANSWER_NOT_IN_OPTIONS", issues)


class JudgeEvidenceEquivalenceTests(unittest.TestCase):
    """P2：判断题 对/错 与 正确/错误 语义相同，不算证据变更。"""

    def test_judge_synonym_is_not_evidence_change(self) -> None:
        from app.services.ai_audit import _changed_evidence_fields
        question = Question(id=1, bank_id=1, type="judge", content="题干", options=None, answer="正确")
        self.assertNotIn("answer", _changed_evidence_fields(question, {"answer": "对"}))
        self.assertIn("answer", _changed_evidence_fields(question, {"answer": "错误"}))



class ApplyPayloadRegressionTests(unittest.TestCase):
    """Q152/Q153：判断题落库归一化、解析来源只在真正改动时标 AI。"""

    def test_judge_answer_normalized_on_apply(self) -> None:
        from app.services.ai_review import _apply_to_question
        question = Question(id=1, bank_id=1, type="judge", content="题干", options=None, answer="错误")
        _apply_to_question(question, {"answer": "对"})
        self.assertEqual(question.answer, "正确")

    def test_explanation_origin_only_when_changed(self) -> None:
        from app.services.ai_review import _apply_to_question
        unchanged = Question(id=1, bank_id=1, type="single", content="题干",
                             options=["A", "B"], answer="A", explanation="旧解析",
                             explanation_origin="human")
        _apply_to_question(unchanged, {"explanation": "旧解析"})
        self.assertEqual(unchanged.explanation_origin, "human", "未改动解析不得改标 AI")
        changed = Question(id=2, bank_id=1, type="single", content="题干",
                           options=["A", "B"], answer="A", explanation="旧解析",
                           explanation_origin="human")
        _apply_to_question(changed, {"explanation": "新解析"})
        self.assertEqual(changed.explanation_origin, "ai")



if __name__ == "__main__":
    unittest.main()
