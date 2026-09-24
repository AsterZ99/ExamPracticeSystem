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
        for ordinal, content in ((0, "牛顿第二定律 F=ma。"), (1, "电场强度与电势。")):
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
    """构造一个合法的 format_fix 候选（带当前题目基线哈希）。"""

    question = db.get(Question, question_id)
    return {
        "base_question_hash": base_question_hash(question),
        "after": {"content": question.content + "（已修正）"},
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
            ai_audit.get_audit_page(db, run_id=run_id, token_id=TOKEN, cursor=0)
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

    def test_finish_requires_full_cursor_unless_partial(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_id = run_id_of(db)
            with self.assertRaises(ToolInputError) as ctx:
                ai_audit.finish_run(
                    db, run_id=run_id, token_id=TOKEN, cursor=1
                )
            self.assertEqual(ctx.exception.code, "AUDIT_INCOMPLETE")
            done = ai_audit.finish_run(
                db, run_id=run_id, token_id=TOKEN, cursor=1, partial=True,
                summary={"note": "提前结束"},
            )
            self.assertTrue(done["is_partial"])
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

    def test_closed_run_stays_readable(self) -> None:
        """§5.7：结束的运行只读保留 —— 分页/检索/状态仍可用。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            ai_audit.finish_run(db, run_id=run_id, token_id=TOKEN, cursor=1)
            page = ai_audit.get_audit_page(
                db, run_id=run_id, token_id=TOKEN, cursor=0
            )
            # 已结束的运行仍可分页/读题（游标被 finish 推到了末尾，
            # 但从 0 重读照样给出全部范围内的题目）。
            self.assertEqual(
                [i["question_id"] for i in page["items"]], [1]
            )
            status = ai_audit.audit_status(db, run_id=run_id, token_id=TOKEN)
            self.assertEqual(status["status"], "completed")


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


if __name__ == "__main__":
    unittest.main()
