"""P5 管理员审核与正式引用（AC-AI-29～33）——SQLite 车道钉边界与形状。

真库车道的事务语义（409 冲突、批量 SAVEPOINT 部分失败）由
`test_ai_review_live.py` 在 PostgreSQL 上复验。
"""

from __future__ import annotations

import unittest

from app.models.ai_audit import (
    AiAuditRun,
    AiProposalBatch,
    AiProposalCitation,
    AiProposalItem,
)
from app.models.attempt import Attempt
from app.models.bank_source_version import BankSourceVersion
from app.models.question import Question
from app.models.question_citation import QuestionSourceCitation
from app.models.source_chunk import SourceChunk
from app.services import ai_audit, ai_review
from app.services.ai_audit import ToolInputError, base_question_hash

from .fixtures import sqlite_session
from .test_ai_mcp_audit import BANK, TOKEN, seed_ready


def submit_format_fix(
    db, run_id: int, *, question_id: int = 1, key: str = "item-1",
    kind: str = "format_fix", risk_flags: list[str] | None = None,
    content_suffix: str = "（已修正）",
) -> dict:
    """构造并提交一个候选（默认 format_fix，带当前基线哈希与引用）。"""

    question = db.get(Question, question_id)
    items = [
        {
            "question_id": question_id,
            "kind": kind,
            "idempotency_key": key,
            "summary": "测试候选",
            "risk_flags": risk_flags or [],
            "citations": [{"chunk_id": 101, "excerpt": "牛顿第二定律 F=ma。"}],
            "candidate": {
                "base_question_hash": base_question_hash(question),
                "after": {"content": question.content + content_suffix},
            },
        }
    ]
    result = ai_audit.submit_proposals(
        db, run_id=run_id, token_id=TOKEN, idempotency_key=f"batch-{key}", items=items
    )
    return result


def make_proposal(db, run_id: int, **kw) -> AiProposalItem:
    submit_format_fix(db, run_id, **kw)
    return (
        db.query(AiProposalItem)
        .filter(AiProposalItem.run_id == run_id)
        .order_by(AiProposalItem.id.desc())
        .first()
    )


class ListAndDetailTests(unittest.TestCase):
    def test_list_pending_and_detail_carry_diff_and_citations(self) -> None:
        """AC-AI-29 的读取面：列表/详情带 before-after 载荷与原文引用。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            make_proposal(db, run_id, key="item-1")

            listed = ai_review.list_proposals(db, run_id=run_id)
            self.assertEqual(listed["total"], 1)
            view = listed["proposals"][0]
            self.assertEqual(view["kind"], "format_fix")
            self.assertEqual(view["status"], "pending")
            self.assertIsNotNone(view["before_snapshot"])
            # before/after 字段 diff 的两端都在响应里（before 是服务端快照）。
            self.assertIn("content", view["before_snapshot"])
            self.assertIn("content", view["after_payload"])
            # 原文定位：引用带 chunk locator 与摘录。
            self.assertEqual(len(view["citations"]), 1)
            citation = view["citations"][0]
            self.assertEqual(citation["chunk_id"], 101)
            self.assertEqual(citation["chunk_locator"], {"page": 1})
            self.assertIn("牛顿第二定律", citation["chunk_preview"])

            detail = ai_review.get_proposal(db, item_id=view["item_id"])
            self.assertIn("question_current", detail)
            self.assertEqual(
                detail["question_current"]["base_question_hash"],
                detail["base_question_hash"],
                "未被修改的题目：当前哈希与 Agent 基线一致",
            )


class DecideTests(unittest.TestCase):
    def test_accept_applies_fields_copies_citations_and_invalidates_cache(self) -> None:
        """AC-AI-29/32：接受改正式题、引用同事务落正式表、缓存失效。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item = make_proposal(db, run_id, key="item-1")
            calls: list[str] = []
            original = ai_review.invalidate_statistics_cache
            ai_review.invalidate_statistics_cache = lambda: calls.append("x")
            try:
                outcome = ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=7, decision="accept"
                )
            finally:
                ai_review.invalidate_statistics_cache = original
            self.assertTrue(outcome.ok)
            self.assertEqual(outcome.status, "accepted")
            self.assertEqual(outcome.applied_fields, ["content"])
            self.assertEqual(outcome.citations_copied, 1)

            question = db.get(Question, 1)
            self.assertIn("（已修正）", question.content)
            self.assertEqual(item.status, "accepted")
            self.assertEqual(item.reviewed_by, 7)
            rows = db.query(QuestionSourceCitation).all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].question_id, 1)
            self.assertEqual(rows[0].chunk_id, 101)
            self.assertEqual(rows[0].source_version_id, 11)
            self.assertIn("牛顿", rows[0].excerpt)
            self.assertEqual(calls, ["x"], "统计缓存应被立即失效")

    def test_accept_edited_uses_admin_payload(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item = make_proposal(db, run_id, key="item-1")
            outcome = ai_review.decide_proposal(
                db,
                item_id=int(item.id),
                admin_user_id=7,
                decision="accept_edited",
                edited_after={"content": "管理员改写后的题干", "tags": ["物理"]},
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(sorted(outcome.applied_fields), ["content", "tags"])
            question = db.get(Question, 1)
            self.assertEqual(question.content, "管理员改写后的题干")
            self.assertEqual(question.tags, ["物理"])

    def test_reject_keeps_question_untouched(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item = make_proposal(db, run_id, key="item-1")
            before_content = db.get(Question, 1).content
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="reject",
                review_comment="证据不足",
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(outcome.status, "rejected")
            self.assertEqual(db.get(Question, 1).content, before_content)
            self.assertEqual(item.review_comment, "证据不足")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)

    def test_suspected_issue_accept_records_rejection_without_payload(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            question = db.get(Question, 1)
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="batch-s",
                items=[{
                    "question_id": 1,
                    "kind": "suspected_issue",
                    "idempotency_key": "s-1",
                    "summary": "疑似答案有误",
                }],
            )
            item = (
                db.query(AiProposalItem)
                .filter(AiProposalItem.run_id == run_id).one()
            )
            before_content = question.content
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(outcome.status, "rejected", "suspected_issue 接受=确认存疑并关闭候选")
            self.assertEqual(db.get(Question, 1).content, before_content)

    def test_invalid_decision_and_missing_item_raise(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=999, admin_user_id=7, decision="accept"
                )
            self.assertEqual(ctx.exception.code, "PROPOSAL_NOT_FOUND")
            with self.assertRaises(ToolInputError) as ctx2:
                ai_review.decide_proposal(
                    db, item_id=1, admin_user_id=7, decision="purge"
                )
            self.assertEqual(ctx2.exception.code, "INVALID_DECISION")

    def test_already_reviewed_raises(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item = make_proposal(db, run_id, key="item-1")
            ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=7, decision="reject"
                )
            self.assertEqual(ctx.exception.code, "PROPOSAL_ALREADY_REVIEWED")

    def test_invalid_after_payload_rejected_before_apply(self) -> None:
        """Q85 的 P5 侧：嵌套结构不合法的载荷在接受前被拒，不写正式题。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item = make_proposal(db, run_id, key="item-1")
            with self.assertRaises(ToolInputError):
                ai_review.decide_proposal(
                    db,
                    item_id=int(item.id),
                    admin_user_id=7,
                    decision="accept_edited",
                    edited_after={"tags": [1, "x"]},
                )
            self.assertEqual(db.get(Question, 1).tags, [])
            self.assertEqual(item.status, "pending")

    def test_second_accept_replaces_formal_citation_excerpt(self) -> None:
        """Q109：同题同 chunk 再次接受新候选时**替换**正式引用行 ——
        不新增行、不保留旧摘录，读取接口与题目一起反映最新证据。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item1 = make_proposal(db, run_id, key="item-1")
            first = ai_review.decide_proposal(
                db, item_id=int(item1.id), admin_user_id=7, decision="accept"
            )
            self.assertEqual(first.citations_copied, 1)
            self.assertEqual(first.citations_updated, 0)

            # 资料原地改写：版本不变、正文与哈希都变（Q105/Q109 场景）。
            chunk = db.get(SourceChunk, 101)
            chunk.content = "新版原文：合外力为零时物体保持匀速直线运动。"
            chunk.content_hash = "c2-new"
            db.commit()

            question = db.get(Question, 1)
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="batch-2",
                items=[{
                    "question_id": 1, "kind": "format_fix",
                    "idempotency_key": "item-2", "summary": "二次候选",
                    "citations": [{
                        "chunk_id": 101,
                        "excerpt": "合外力为零时物体保持匀速直线运动。",
                    }],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"content": question.content + "（二次修正）"},
                    },
                }],
            )
            item2 = (
                db.query(AiProposalItem)
                .filter(AiProposalItem.run_id == run_id)
                .order_by(AiProposalItem.id.desc())
                .first()
            )
            second = ai_review.decide_proposal(
                db, item_id=int(item2.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(second.ok)
            self.assertEqual(second.citations_copied, 0, "同组合不新增行")
            self.assertEqual(second.citations_updated, 1, "替换既有正式引用行")
            self.assertEqual(second.citations_removed, 0, "同键命中不删除")
            rows = db.query(QuestionSourceCitation).all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].source_version_id, 11)
            self.assertIn("合外力为零", rows[0].excerpt, "正式引用换成新摘录")
            view = ai_review.list_question_citations(db, question_id=1)
            self.assertIn("合外力为零", view["citations"][0]["excerpt"])
            self.assertIn("（二次修正）", db.get(Question, 1).content)

    def test_switch_to_another_chunk_replaces_whole_citation_set(self) -> None:
        """Q111：改用**不同 chunk** 再次接受时替换整题引用集合 ——
        旧 chunk 的行被删除，正式引用只反映本次候选的证据
        （第十六轮审计场景：新旧依据不允许并列为"当前正式引用"）。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item1 = make_proposal(db, run_id, key="item-1")
            first = ai_review.decide_proposal(
                db, item_id=int(item1.id), admin_user_id=7, decision="accept"
            )
            self.assertEqual(first.citations_copied, 1)
            self.assertEqual(first.citations_removed, 0)

            question = db.get(Question, 1)
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="batch-2",
                items=[{
                    "question_id": 1, "kind": "format_fix",
                    "idempotency_key": "item-2", "summary": "改用另一块证据",
                    "citations": [{"chunk_id": 102, "excerpt": "电场强度与电势。"}],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"content": question.content + "（换证据）"},
                    },
                }],
            )
            item2 = (
                db.query(AiProposalItem)
                .filter(AiProposalItem.run_id == run_id)
                .order_by(AiProposalItem.id.desc())
                .first()
            )
            second = ai_review.decide_proposal(
                db, item_id=int(item2.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(second.ok)
            self.assertEqual(second.citations_copied, 1, "新 chunk 新增一行")
            self.assertEqual(second.citations_updated, 0)
            self.assertEqual(second.citations_removed, 1, "旧 chunk 的行被移除")
            rows = db.query(QuestionSourceCitation).all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].chunk_id, 102, "只剩本次接受的依据")
            view = ai_review.list_question_citations(db, question_id=1)
            self.assertEqual([c["chunk_id"] for c in view["citations"]], [102])

    def test_accept_without_citations_keeps_existing_citation_set(self) -> None:
        """Q113：无引用的非事实候选（接受/编辑后接受）保留原正式引用 ——
        不能因空引用集合把题目已有全部来源清空（第十七轮审计复现：
        removed=1、正式引用 1 → 0 行），覆盖结构/语言与编辑后接受。"""

        for kind, decision in (
            ("format_fix", "accept"),
            ("structural_fix", "accept"),
            ("language_fix", "accept"),
            ("format_fix", "accept_edited"),
        ):
            with self.subTest(kind=kind, decision=decision):
                with sqlite_session() as db:
                    seed_ready(db, questions=1)
                    run_id = ai_audit.start_run(
                        db, token_id=TOKEN, bank_id=BANK, page_size=10
                    )["run_id"]
                    # 第一步：带证据的事实候选建立正式引用（1 行）。
                    item1 = make_proposal(db, run_id, key="item-1", kind="factual_fix")
                    first = ai_review.decide_proposal(
                        db, item_id=int(item1.id), admin_user_id=7, decision="accept"
                    )
                    self.assertEqual(first.citations_copied, 1)

                    # 第二步：无 citation 的非事实候选（只改标点排布 —— Q116
                    # 起无引用候选能动的题干只剩纯排版，信息字符不变）。
                    question = db.get(Question, 1)
                    ai_audit.submit_proposals(
                        db, run_id=run_id, token_id=TOKEN,
                        idempotency_key="batch-nocit",
                        items=[{
                            "question_id": 1, "kind": kind,
                            "idempotency_key": "item-nocit",
                            "summary": "仅格式修正",
                            "candidate": {
                                "base_question_hash": base_question_hash(question),
                                "after": {"content": question.content + "。"},
                            },
                        }],
                    )
                    item2 = (
                        db.query(AiProposalItem)
                        .filter(AiProposalItem.run_id == run_id)
                        .order_by(AiProposalItem.id.desc())
                        .first()
                    )
                    edited = (
                        {"content": question.content + "？"}
                        if decision == "accept_edited" else None
                    )
                    second = ai_review.decide_proposal(
                        db, item_id=int(item2.id), admin_user_id=7,
                        decision=decision, edited_after=edited,
                    )
                    self.assertTrue(second.ok)
                    self.assertEqual(second.citations_copied, 0)
                    self.assertEqual(second.citations_updated, 0)
                    self.assertEqual(second.citations_removed, 0, "不得删除旧来源")
                    rows = db.query(QuestionSourceCitation).all()
                    self.assertEqual(len(rows), 1, "原正式引用保留")
                    self.assertEqual(rows[0].chunk_id, 101)
                    view = ai_review.list_question_citations(db, question_id=1)
                    self.assertEqual([c["chunk_id"] for c in view["citations"]], [101])


class ConflictTests(unittest.TestCase):
    def test_question_modified_after_read_marks_conflict_and_refuses(self) -> None:
        """AC-AI-30：题目被改后决策 → 状态 conflict + QUESTION_CHANGED，
        旧载荷绝不覆盖当前内容（服务层抛错，REST 层映射 409）。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item = make_proposal(db, run_id, key="item-1")
            # Agent 提交之后、审核之前，题目被（别的管理员/导入）改了。
            question = db.get(Question, 1)
            question.answer = "B"
            db.commit()
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=7, decision="accept"
                )
            self.assertEqual(ctx.exception.code, "QUESTION_CHANGED")
            db.expire(item)
            self.assertEqual(item.status, "conflict", "冲突候选落 conflict 状态供管理员辨认")
            self.assertIn("B", db.get(Question, 1).answer, "当前内容未被旧载荷覆盖")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)


class BatchTests(unittest.TestCase):
    def test_batch_partial_failure_keeps_successful_items(self) -> None:
        """AC-AI-31：批量接受逐项事务 —— 冲突项失败不回滚成功项。"""

        with sqlite_session() as db:
            seed_ready(db, questions=3)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            ok_item = make_proposal(db, run_id, key="item-1", question_id=1)
            conflict_item = make_proposal(db, run_id, key="item-2", question_id=2)
            # 让第 2 题在提交后变化 → 冲突。
            db.get(Question, 2).answer = "B"
            db.commit()
            result = ai_review.batch_decide(
                db,
                run_id=run_id,
                item_ids=[int(ok_item.id), int(conflict_item.id)],
                admin_user_id=7,
                decision="accept",
            )
            self.assertEqual(result["accepted_count"], 1)
            self.assertEqual(result["failed_count"], 1)
            by_id = {r["item_id"]: r for r in result["results"]}
            self.assertTrue(by_id[int(ok_item.id)]["ok"])
            self.assertEqual(by_id[int(ok_item.id)]["status"], "accepted")
            self.assertFalse(by_id[int(conflict_item.id)]["ok"])
            self.assertEqual(by_id[int(conflict_item.id)]["code"], "QUESTION_CHANGED")
            self.assertIn("（已修正）", db.get(Question, 1).content)
            self.assertEqual(db.get(Question, 2).content, "第 2 题：牛顿第二定律的公式是什么？")

    def test_batch_rejects_risk_flagged_items(self) -> None:
        """AC-AI-27 → 批量红线：带风险标记的候选不能批量接受（逐项可以）。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            risky = make_proposal(
                db, run_id, key="item-1", question_id=1,
                risk_flags=["insufficient_evidence"],
            )
            clean = make_proposal(db, run_id, key="item-2", question_id=2)
            result = ai_review.batch_decide(
                db,
                run_id=run_id,
                item_ids=[int(risky.id), int(clean.id)],
                admin_user_id=7,
                decision="accept",
            )
            by_id = {r["item_id"]: r for r in result["results"]}
            self.assertFalse(by_id[int(risky.id)]["ok"])
            self.assertEqual(by_id[int(risky.id)]["code"], "BATCH_RISK_FLAG_BLOCKED")
            self.assertTrue(by_id[int(clean.id)]["ok"])
            # 风险项未被消耗，仍可逐项决策。
            outcome = ai_review.decide_proposal(
                db, item_id=int(risky.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(outcome.ok)

    def test_batch_reject_works_and_empty_batch_raises(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item1 = make_proposal(db, run_id, key="item-1", question_id=1)
            item2 = make_proposal(db, run_id, key="item-2", question_id=2)
            result = ai_review.batch_decide(
                db, run_id=run_id, item_ids=[int(item1.id), int(item2.id)],
                admin_user_id=7, decision="reject", review_comment="批量驳回",
            )
            self.assertEqual(result["accepted_count"], 2)
            self.assertEqual(result["failed_count"], 0)
            self.assertEqual(
                db.query(AiProposalItem).filter_by(run_id=run_id).all()[0].status,
                "rejected",
            )
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.batch_decide(
                    db, run_id=run_id, item_ids=[], admin_user_id=7, decision="accept"
                )
            self.assertEqual(ctx.exception.code, "EMPTY_BATCH")


class HistorySnapshotTests(unittest.TestCase):
    def test_attempt_snapshot_unchanged_after_accept(self) -> None:
        """AC-AI-33：接受只改 questions 当前行 —— 已提交 attempt 的
        question_snapshot（开考时冻结）保持原样；后续练习读到新内容。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item = make_proposal(db, run_id, key="item-1")
            old_content = db.get(Question, 1).content
            attempt = Attempt(
                answers={"1": "A"},
                question_ids=[1],
                question_snapshot=[
                    {"question_id": 1, "content": old_content, "answer": "A"}
                ],
            )
            db.add(attempt)
            db.commit()
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(outcome.ok)
            db.expire(attempt)
            self.assertEqual(
                attempt.question_snapshot,
                [{"question_id": 1, "content": old_content, "answer": "A"}],
                "历史成绩的题目快照保持不变",
            )
            self.assertIn("（已修正）", db.get(Question, 1).content, "后续练习读到新内容")


class CitationValidityTests(unittest.TestCase):
    """Q99：接受前复核引用仍在运行快照、chunk 版本归属一致且资料未禁用。"""

    def _prepare(self, db):
        seed_ready(db, questions=1)
        run_id = ai_audit.start_run(db, token_id=TOKEN, bank_id=BANK, page_size=10)["run_id"]
        item = make_proposal(db, run_id, key="item-1")
        return run_id, item

    def _assert_stale(self, db, item, content_before: str) -> None:
        with self.assertRaises(ToolInputError) as ctx:
            ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
        self.assertEqual(ctx.exception.code, "CITATION_STALE")
        db.expire(item)
        self.assertEqual(item.status, "pending", "引用失效不落终态，管理员对照现状重新决策")
        self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
        self.assertEqual(db.get(Question, 1).content, content_before)

    def test_accept_refuses_when_binding_disabled(self) -> None:
        with sqlite_session() as db:
            _, item = self._prepare(db)
            binding = db.query(BankSourceVersion).filter_by(bank_id=BANK).one()
            binding.is_active = False
            db.commit()
            self._assert_stale(db, item, db.get(Question, 1).content)

    def test_accept_refuses_after_unbind(self) -> None:
        with sqlite_session() as db:
            _, item = self._prepare(db)
            binding = db.query(BankSourceVersion).filter_by(bank_id=BANK).one()
            db.delete(binding)
            db.commit()
            self._assert_stale(db, item, db.get(Question, 1).content)

    def test_accept_refuses_when_chunk_moved_to_other_version(self) -> None:
        with sqlite_session() as db:
            _, item = self._prepare(db)
            # 资料重建的库内形状：chunk 被重新归属到别的版本（RESTRICT 挡
            # 物理删除，重挂版本是重建交错的真实形态）。
            db.get(SourceChunk, 101).source_version_id = 999
            db.commit()
            self._assert_stale(db, item, db.get(Question, 1).content)

    def test_accept_refuses_when_version_left_run_snapshot(self) -> None:
        with sqlite_session() as db:
            run_id, item = self._prepare(db)
            db.get(AiAuditRun, run_id).source_version_ids = []
            db.commit()
            self._assert_stale(db, item, db.get(Question, 1).content)

    def test_citation_records_submit_time_chunk_hash(self) -> None:
        """Q105（迁移 042）：提交时把 chunk 的 content_hash 记进暂存引用。"""

        with sqlite_session() as db:
            self._prepare(db)
            stored_hash = db.get(SourceChunk, 101).content_hash
            citation = db.query(AiProposalCitation).one()
            self.assertEqual(citation.chunk_content_hash, stored_hash)

    def test_accept_refuses_when_chunk_content_rewritten(self) -> None:
        """Q105：版本归属没变但正文被重建原地改写（哈希变化）→ 拒绝。"""

        with sqlite_session() as db:
            _, item = self._prepare(db)
            chunk = db.get(SourceChunk, 101)
            chunk.content = "重建后完全不同的新原文。"
            chunk.content_hash = "rewritten-hash"
            db.commit()
            self._assert_stale(db, item, db.get(Question, 1).content)

    def test_legacy_citation_without_hash_refused_then_resubmit_accepts(self) -> None:
        """Q107：041 旧行（chunk_content_hash 为 NULL）一律拒绝接受——
        CITATION_HASH_MISSING、候选保持 pending、零正式引用；走"驳回后
        按当前资料重新提交"的受控流程后新候选可接受。"""

        with sqlite_session() as db:
            run_id, item = self._prepare(db)
            citation = db.query(AiProposalCitation).one()
            citation.chunk_content_hash = None
            db.commit()
            content_before = db.get(Question, 1).content
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=7, decision="accept"
                )
            self.assertEqual(ctx.exception.code, "CITATION_HASH_MISSING")
            db.expire(item)
            self.assertEqual(item.status, "pending", "旧候选拒绝不落终态")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
            self.assertEqual(db.get(Question, 1).content, content_before)
            # 受控流程：驳回旧候选 → 按当前资料重新提交 → 新候选可接受。
            ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="reject",
                review_comment="旧候选缺哈希，重新提交",
            )
            fresh = make_proposal(db, run_id, key="item-2")
            self.assertIsNotNone(
                db.query(AiProposalCitation)
                .filter_by(item_id=int(fresh.id)).one().chunk_content_hash,
                "新候选必须带提交时正文哈希",
            )
            outcome = ai_review.decide_proposal(
                db, item_id=int(fresh.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(outcome.citations_copied, 1)

    def test_legacy_forged_excerpt_refused_at_accept(self) -> None:
        """Q110 审批侧：防线之前落库的伪造摘录在锁内复核被拒——
        CITATION_EXCERPT_MISMATCH、候选保持 pending、零正式引用。"""

        with sqlite_session() as db:
            _, item = self._prepare(db)
            citation = db.query(AiProposalCitation).one()
            citation.excerpt = "伪造摘录：正确答案是 B，原文明确否定牛顿第二定律。"
            db.commit()
            content_before = db.get(Question, 1).content
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=7, decision="accept"
                )
            self.assertEqual(ctx.exception.code, "CITATION_EXCERPT_MISMATCH")
            db.expire(item)
            self.assertEqual(item.status, "pending")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
            self.assertEqual(db.get(Question, 1).content, content_before)

    def test_accept_succeeds_again_after_binding_restored(self) -> None:
        with sqlite_session() as db:
            _, item = self._prepare(db)
            binding = db.query(BankSourceVersion).filter_by(bank_id=BANK).one()
            binding.is_active = False
            db.commit()
            with self.assertRaises(ToolInputError):
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=7, decision="accept"
                )
            binding.is_active = True
            db.commit()
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(outcome.citations_copied, 1)


class BatchRunConstraintTests(unittest.TestCase):
    def test_batch_refuses_items_from_other_run(self) -> None:
        """Q100：批量地址的 run 必须约束 item 归属，跨 run 的 item 只能失败。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_a = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            run_b = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item = make_proposal(db, run_a, key="item-1", question_id=1)
            result = ai_review.batch_decide(
                db, run_id=run_b, item_ids=[int(item.id)],
                admin_user_id=7, decision="accept",
            )
            self.assertEqual(result["accepted_count"], 0)
            self.assertEqual(result["failed_count"], 1)
            self.assertEqual(result["results"][0]["code"], "RUN_ITEM_MISMATCH")
            db.expire(item)
            self.assertEqual(item.status, "pending", "跨 run 的候选不被消耗")

    def test_batch_rejects_duplicate_item_ids(self) -> None:
        """Q106：重复 item ID 整批拒绝——否则第一轮的成功结果会被第二轮的
        PROPOSAL_ALREADY_REVIEWED 覆盖，报告全失败而库内已写入、缓存不失效。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item = make_proposal(db, run_id, key="item-1", question_id=1)
            other = make_proposal(db, run_id, key="item-2", question_id=2)
            calls: list[str] = []
            original = ai_review.invalidate_statistics_cache
            ai_review.invalidate_statistics_cache = lambda: calls.append("x")
            try:
                # 纯重复。
                with self.assertRaises(ToolInputError) as ctx:
                    ai_review.batch_decide(
                        db, run_id=run_id,
                        item_ids=[int(item.id), int(item.id)],
                        admin_user_id=7, decision="accept",
                    )
                self.assertEqual(ctx.exception.code, "DUPLICATE_ITEM_IDS")
                # 混合重复/唯一同样整批拒绝，不做部分处理。
                with self.assertRaises(ToolInputError) as ctx2:
                    ai_review.batch_decide(
                        db, run_id=run_id,
                        item_ids=[int(other.id), int(item.id), int(item.id)],
                        admin_user_id=7, decision="accept",
                    )
                self.assertEqual(ctx2.exception.code, "DUPLICATE_ITEM_IDS")
            finally:
                ai_review.invalidate_statistics_cache = original
            self.assertEqual(calls, [], "被拒绝的批次不得触发缓存失效")
            db.expire(item)
            db.expire(other)
            self.assertEqual(item.status, "pending")
            self.assertEqual(other.status, "pending")
            # 合法批次照常工作且缓存失效由真实成功数触发。
            ai_review.invalidate_statistics_cache = lambda: calls.append("y")
            try:
                result = ai_review.batch_decide(
                    db, run_id=run_id,
                    item_ids=[int(item.id), int(other.id)],
                    admin_user_id=7, decision="accept",
                )
            finally:
                ai_review.invalidate_statistics_cache = original
            self.assertEqual(result["accepted_count"], 2)
            self.assertEqual(calls, ["y"])


class BatchFilterTests(unittest.TestCase):
    """Q103 残余：批次筛选（服务端参数 + 批次列表端点数据源）。"""

    def test_filter_by_batch_and_list_batches(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            # 同批双 item（一个批次级幂等键），两题共享 batch_id。
            question1 = db.get(Question, 1)
            question2 = db.get(Question, 2)
            result = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="batch-both",
                items=[
                    {
                        "question_id": 1, "kind": "format_fix",
                        "idempotency_key": "item-1", "summary": "测试候选",
                        "citations": [{"chunk_id": 101, "excerpt": "牛顿第二定律 F=ma。"}],
                        "candidate": {
                            "base_question_hash": base_question_hash(question1),
                            "after": {"content": question1.content + "（已修正）"},
                        },
                    },
                    {
                        "question_id": 2, "kind": "format_fix",
                        "idempotency_key": "item-2", "summary": "测试候选",
                        "citations": [{"chunk_id": 102, "excerpt": "电场强度与电势。"}],
                        "candidate": {
                            "base_question_hash": base_question_hash(question2),
                            "after": {"content": question2.content + "（已修正）"},
                        },
                    },
                ],
            )
            db.flush()
            items = (
                db.query(AiProposalItem)
                .filter(AiProposalItem.run_id == run_id)
                .order_by(AiProposalItem.id)
                .all()
            )
            self.assertEqual(len(items), 2)
            item1, item2 = items
            self.assertIsNotNone(item1.batch_id)
            self.assertEqual(item1.batch_id, item2.batch_id, "同批提交共批次")
            del result

            by_batch = ai_review.list_proposals(db, run_id=run_id, batch_id=int(item1.batch_id))
            self.assertEqual(by_batch["total"], 2)
            self.assertEqual(
                ai_review.list_proposals(db, run_id=run_id, batch_id=999999)["total"], 0
            )
            # 视图带 batch_id，页面下拉/表格可以直接用。
            self.assertEqual(by_batch["proposals"][0]["batch_id"], int(item1.batch_id))

            listed = ai_review.list_batches(db, run_id=run_id)
            self.assertEqual(len(listed["batches"]), 1)
            batch = listed["batches"][0]
            self.assertEqual(batch["batch_id"], int(item1.batch_id))
            self.assertEqual(batch["item_count"], 2)
            self.assertEqual(batch["pending_count"], 2)
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.list_batches(db, run_id=999999)
            self.assertEqual(ctx.exception.code, "RUN_NOT_FOUND")


class ListFilterTests(unittest.TestCase):
    """Q103：服务端题库/kind/风险筛选与非法值拒绝。"""

    def _seed_two(self, db):
        seed_ready(db, questions=2)
        run_id = ai_audit.start_run(db, token_id=TOKEN, bank_id=BANK, page_size=10)["run_id"]
        clean = make_proposal(db, run_id, key="item-1", question_id=1)
        risky = make_proposal(
            db, run_id, key="item-2", question_id=2,
            kind="answer_fix", risk_flags=["insufficient_evidence"],
        )
        return run_id, clean, risky

    def test_filter_by_kind_risk_and_bank(self) -> None:
        with sqlite_session() as db:
            run_id, clean, risky = self._seed_two(db)
            by_kind = ai_review.list_proposals(db, run_id=run_id, kind="format_fix")
            self.assertEqual(by_kind["total"], 1)
            self.assertEqual(by_kind["proposals"][0]["item_id"], int(clean.id))
            by_risk = ai_review.list_proposals(
                db, run_id=run_id, risk_flag="insufficient_evidence"
            )
            self.assertEqual(by_risk["total"], 1)
            self.assertEqual(by_risk["proposals"][0]["item_id"], int(risky.id))
            by_bank = ai_review.list_proposals(db, bank_id=BANK, status="all")
            self.assertEqual(by_bank["total"], 2)
            self.assertEqual(
                ai_review.list_proposals(db, bank_id=999, status="all")["total"], 0
            )
            cross_risk = ai_review.list_proposals(
                db, run_id=run_id, kind="answer_fix", risk_flag="insufficient_evidence"
            )
            self.assertEqual(cross_risk["total"], 1)
            self.assertEqual(cross_risk["proposals"][0]["item_id"], int(risky.id))

    def test_invalid_filter_values_raise(self) -> None:
        with sqlite_session() as db:
            self._seed_two(db)
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.list_proposals(db, kind="purge")
            self.assertEqual(ctx.exception.code, "INVALID_KIND")
            with self.assertRaises(ToolInputError) as ctx2:
                ai_review.list_proposals(db, risk_flag="nonexistent_flag")
            self.assertEqual(ctx2.exception.code, "INVALID_RISK_FLAG")


class QuestionCitationsReadTests(unittest.TestCase):
    """Q102：正式引用的受控读取入口，暂存引用不混入。"""

    def test_formal_citations_readable_after_accept(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item = make_proposal(db, run_id, key="item-1")
            self.assertEqual(
                ai_review.list_question_citations(db, question_id=1)["citations"], [],
                "接受前题目没有正式引用",
            )
            ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            view = ai_review.list_question_citations(db, question_id=1)
            self.assertEqual(len(view["citations"]), 1)
            citation = view["citations"][0]
            self.assertEqual(citation["chunk_id"], 101)
            self.assertEqual(citation["source_version_id"], 11)
            self.assertIn("牛顿", citation["chunk_preview"])
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.list_question_citations(db, question_id=999)
            self.assertEqual(ctx.exception.code, "QUESTION_NOT_FOUND")


class EvidenceRequirementTests(unittest.TestCase):
    """Q115：无引用候选不得改变证据字段（answer/explanation/options）。

    提交侧（validate/submit 同源）与审批侧（accept 的原载荷、accept_edited
    的最终载荷）按同一判定拒绝；拒绝发生在改题/写引用之前 —— 题目与正式
    引用零部分写入。带引用候选的证据变更不受影响：引用随接受替换。
    """

    def _run(self, db, *, questions: int = 1) -> int:
        seed_ready(db, questions=questions)
        return ai_audit.start_run(
            db, token_id=TOKEN, bank_id=BANK, page_size=10
        )["run_id"]

    def _insert_legacy_item(
        self, db, run_id: int, *, question_id: int, key: str,
        after: dict | None = None,
    ) -> AiProposalItem:
        """直接插入一条"提交侧防线之前落库"的无引用候选。

        默认载荷改答案（Q115），`after` 可换成题干改写等其它证据变更。
        """

        batch = AiProposalBatch(
            run_id=run_id, token_id=TOKEN,
            idempotency_key=f"legacy-batch-{key}", item_count=1,
        )
        db.add(batch)
        db.flush()
        item = AiProposalItem(
            batch_id=int(batch.id), run_id=run_id, bank_id=BANK,
            question_id=question_id, kind="format_fix",
            base_question_hash=base_question_hash(db.get(Question, question_id)),
            after_payload=after or {"answer": "B"}, risk_flags=[],
            agent_idempotency_key=key, status="pending", validation_result={},
        )
        db.add(item)
        db.commit()
        return item

    def test_submit_rejects_evidence_change_without_citations(self) -> None:
        """提交侧：answer/explanation/options 任一实际变更都需要引用；
        值相等视为未变。Q116 起题干也是潜在事实字段 —— 无引用候选只能做
        纯排版变换，改字/改数字/改考点一律被拒。"""

        with sqlite_session() as db:
            run_id = self._run(db)
            question = db.get(Question, 1)
            base = {"base_question_hash": base_question_hash(question)}
            for after in (
                {"answer": "B"},
                {"explanation": "改写后的解析。"},
                {"options": {"A": "F=ma", "B": "E=mc^2（改写）"}},
                # Q116：题干改考点（第十九轮审计复现场景）。
                {"content": "爱因斯坦质能方程 E=mc² 对应哪个选项？"},
                # Q116：单字改写（错别字以外的事实改动同样无机械凭据）。
                {"content": question.content.replace("牛顿", "爱因斯坦")},
                # Q116：标点搬运改变数值 —— 数字串切分不同。
                {"content": "波长约为 0.5 米。"},
            ):
                with self.subTest(rejected=after):
                    if "content" in after and "0.5" in after["content"]:
                        # 前置条件：当前题干不含 "0.5"，避免"值未变"混入。
                        self.assertNotIn("0.5", question.content)
                    result = ai_audit.validate_candidate(
                        db, run_id=run_id, token_id=TOKEN, question_id=1,
                        kind="format_fix", candidate={**base, "after": after},
                        citations=[],
                    )
                    self.assertFalse(result["can_submit"])
                    self.assertIn(
                        "CITATION_REQUIRED_FOR_EVIDENCE",
                        {e["code"] for e in result["errors"]},
                    )
            # submit 与 validate 同源：整项报错、不落暂存区。
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="q115-bad",
                items=[{
                    "idempotency_key": "i-bad", "question_id": 1,
                    "kind": "format_fix",
                    "candidate": {**base, "after": {"answer": "B"}},
                    "citations": [],
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"],
                "CITATION_REQUIRED_FOR_EVIDENCE",
            )
            # Q116：题干改考点在 submit 侧同样整项拒绝。
            rewritten = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="q116-bad",
                items=[{
                    "idempotency_key": "i-bad-content", "question_id": 1,
                    "kind": "format_fix", "citations": [],
                    "candidate": {
                        **base,
                        "after": {"content": "爱因斯坦质能方程 E=mc² 对应哪个选项？"},
                    },
                }],
            )
            self.assertEqual(rewritten["staged_count"], 0)
            self.assertEqual(
                rewritten["results"][0]["errors"][0]["code"],
                "CITATION_REQUIRED_FOR_EVIDENCE",
            )
            # 放行：值未变的 answer；tags（纯展示字段）；题干纯排版变换
            # （标点替换/追加、宽度折叠）。注意：给题干加首尾空白会引入
            # WHITESPACE_EDGE 规则违规，不属于"纯排版"放行样本。
            for allowed_after in (
                {"answer": "A"},
                {"tags": ["力学"]},
                {"content": question.content + "。"},
                {"content": question.content.replace("？", "?")},
                # 宽度折叠：ASCII → 全角（NFKC 归一后信息字符与数字串一致）。
                {"content": question.content.replace("1", "１")},
            ):
                with self.subTest(allowed=allowed_after):
                    result = ai_audit.validate_candidate(
                        db, run_id=run_id, token_id=TOKEN, question_id=1,
                        kind="format_fix",
                        candidate={**base, "after": allowed_after},
                        citations=[],
                    )
                    self.assertEqual(result["errors"], [])
                    self.assertTrue(result["can_submit"])
            # 放行：带引用的答案变更（证据随候选携带）。
            with_citation = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="answer_fix",
                candidate={**base, "after": {"answer": "B"}},
                citations=[{"chunk_id": 101, "excerpt": "牛顿第二定律 F=ma。"}],
            )
            self.assertEqual(with_citation["errors"], [])
            self.assertTrue(with_citation["can_submit"])

    def test_approval_rejects_evidence_change_without_citations_zero_write(
        self,
    ) -> None:
        """审批侧：无引用候选 accept_edited 改答案按最终载荷拒绝（题目与
        引用零部分写入、候选仍 pending）；提交侧防线之前落库的旧候选在
        普通 accept 路径同样被拦。Q116 起题干事实改写走同一判定。"""

        with sqlite_session() as db:
            run_id = self._run(db)
            question = db.get(Question, 1)
            original_content = question.content
            # 无引用的纯排版候选（合法暂存，Q116 起无引用只能改到这个程度）。
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="batch-nocit",
                items=[{
                    "question_id": 1, "kind": "format_fix",
                    "idempotency_key": "item-nocit", "summary": "无引用格式候选",
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"content": original_content + "。"},
                    },
                }],
            )
            item = (
                db.query(AiProposalItem)
                .filter(AiProposalItem.run_id == run_id)
                .order_by(AiProposalItem.id.desc())
                .first()
            )
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=7,
                    decision="accept_edited", edited_after={"answer": "B"},
                )
            self.assertEqual(ctx.exception.code, "CITATION_REQUIRED_FOR_EVIDENCE")
            db.expire(item)
            self.assertEqual(item.status, "pending", "拒绝不落终态")
            self.assertEqual(db.get(Question, 1).answer, "A", "答案零写入")
            self.assertEqual(
                db.get(Question, 1).content, original_content,
                "编辑载荷未部分写入题干",
            )
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
            # Q116：编辑后接受的**题干改写**同样被拦（第十九轮审计口径：
            # 题干是潜在事实字段，无引用不得自动改写）。
            with self.assertRaises(ToolInputError) as ctx_stem:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=7,
                    decision="accept_edited",
                    edited_after={"content": "爱因斯坦质能方程对应哪个选项？"},
                )
            self.assertEqual(
                ctx_stem.exception.code, "CITATION_REQUIRED_FOR_EVIDENCE"
            )
            db.expire(item)
            self.assertEqual(item.status, "pending")
            self.assertEqual(db.get(Question, 1).content, original_content)
            # 原载荷（纯排版）接受仍可 —— Q113 的无引用语义保留。
            accepted = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(accepted.ok)
            self.assertEqual(accepted.applied_fields, ["content"])
            self.assertEqual(accepted.citations_copied, 0)
            self.assertEqual(db.get(Question, 1).content, original_content + "。")

            # 旧候选（直接插入、无引用、载荷改答案）：普通 accept 同样拦。
            legacy = self._insert_legacy_item(
                db, run_id, question_id=1, key="legacy-nocit"
            )
            with self.assertRaises(ToolInputError) as ctx2:
                ai_review.decide_proposal(
                    db, item_id=int(legacy.id), admin_user_id=7, decision="accept",
                )
            self.assertEqual(ctx2.exception.code, "CITATION_REQUIRED_FOR_EVIDENCE")
            db.expire(legacy)
            self.assertEqual(legacy.status, "pending")
            self.assertEqual(db.get(Question, 1).answer, "A")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)

            # Q116：旧候选改题干事实 —— 普通 accept 与 accept_edited 都拦，
            # 题干与正式引用零部分写入。
            current = db.get(Question, 1).content
            legacy_stem = self._insert_legacy_item(
                db, run_id, question_id=1, key="legacy-stem",
                after={"content": "爱因斯坦质能方程 E=mc² 对应哪个选项？"},
            )
            for decision, edited in (
                ("accept", None),
                ("accept_edited", {"content": "改写后的题干，考点已换。"}),
            ):
                with self.subTest(decision=decision):
                    with self.assertRaises(ToolInputError) as ctx3:
                        ai_review.decide_proposal(
                            db, item_id=int(legacy_stem.id), admin_user_id=7,
                            decision=decision, edited_after=edited,
                        )
                    self.assertEqual(
                        ctx3.exception.code, "CITATION_REQUIRED_FOR_EVIDENCE"
                    )
                    db.expire(legacy_stem)
                    self.assertEqual(legacy_stem.status, "pending")
                    self.assertEqual(db.get(Question, 1).content, current)

    def test_typography_whitelist_keeps_semantic_characters(self) -> None:
        """Q117：无引用可接受的"纯排版"是**安全变换白名单**（宽度折叠 +
        空白/句读装饰的上下文忽略）。负号、上标/下标、数学式（阶乘）与
        单位连字保留语义 —— 删除/折叠这些字符的题干改写必须携带引用
        （第二十轮审计复现：`-5°C`→`5°C`、`2²=4`→`22=4` 曾被误判为
        纯排版）。"""

        cases = (
            # 负样本：语义字符被删除/折叠 —— 必须拒绝。
            ("气温为 -5°C，是否低于零度？", "气温为 5°C，是否低于零度？", False),
            ("判断：2² = 4 是否正确？", "判断：22 = 4 是否正确？", False),
            ("水的化学式是 H₂O。", "水的化学式是 H2O。", False),
            ("波长约为 0.5 米。", "波长约为 05 米。", False),
            ("样本共 1,000 个。", "样本共 1000 个。", False),
            ("样本共 1 000 个。", "样本共 1000 个。", False),
            ("求 n! 的值。", "求 n 的值。", False),
            # 单位连字（℃）不做兼容分解：变化同样要求引用（保守）。
            ("温度 20℃。", "温度 20°C。", False),
            # 复核前加固（2026-10-04）：码位不同的减号（U+2212）、连字符
            # （U+2010/U+2011）、乘号（U+00D7）一律不予等价（保守方向），
            # NBSP 与空格一样按数值分隔符保留。
            ("气温为 −5°C。", "气温为 -5°C。", False),
            ("间隔 a‐b‑c。", "间隔 a-b-c。", False),
            ("样本 1\u00a0000 个。", "样本 1000 个。", False),
            ("压强 2×3 帕。", "压强 2*3 帕。", False),
            # 正样本：白名单内的排版变换 —— 放行。
            ("气温为 -5°C，是否低于零度？", "气温为 -5°C，是否低于零度?", True),
            ("温度 20 ℃", "温度 20℃", True),
            ("第 1 题：牛顿第二定律。", "第1题:牛顿第二定律", True),
            ("第 1 题。", "第 １ 题", True),
            ("-5°C 与 5°C 不同。", "-5°C与5°C不同", True),
            # 全角 ASCII 变体仍按宽度折叠放行（U+FF0D / U+FF05）。
            ("气温为 －5°C。", "气温为 -5°C。", True),
            ("占比 50％", "占比 50%", True),
        )
        for before, after, expected in cases:
            with self.subTest(before=before, after=after):
                self.assertEqual(
                    ai_audit._is_typography_only(before, after),
                    expected,
                    "纯排版判定与白名单预期不一致",
                )

    def test_minus_sign_stem_rewrite_without_citations_rejected(self) -> None:
        """第二十轮审计 Q117 复现（SQLite 车道）：题干为"气温为 -5°C，
        是否低于零度？"时，无引用候选把负号删掉改成 "气温为 5°C..."
        在提交侧与审批侧都被拒；拒绝发生在改题之前 —— 题干、答案、
        候选终态与正式引用零部分写入。无引用能做的只剩白名单内的排版
        变换（`？`→`?`）。"""

        with sqlite_session() as db:
            run_id = self._run(db)
            question = db.get(Question, 1)
            question.content = "气温为 -5°C，是否低于零度？"
            db.commit()
            question = db.get(Question, 1)
            base = {"base_question_hash": base_question_hash(question)}
            rewritten = "气温为 5°C，是否低于零度？"
            # 提交侧：validate 与 submit 同源拒绝。
            result = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix",
                candidate={**base, "after": {"content": rewritten}},
                citations=[],
            )
            self.assertFalse(result["can_submit"])
            self.assertIn(
                "CITATION_REQUIRED_FOR_EVIDENCE",
                {e["code"] for e in result["errors"]},
            )
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="q117-bad",
                items=[{
                    "idempotency_key": "q117-bad-item", "question_id": 1,
                    "kind": "format_fix", "citations": [],
                    "candidate": {**base, "after": {"content": rewritten}},
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"],
                "CITATION_REQUIRED_FOR_EVIDENCE",
            )
            # 审批侧：提交侧防线之前落库的旧候选（普通 accept）同样被拦。
            legacy = self._insert_legacy_item(
                db, run_id, question_id=1, key="legacy-q117",
                after={"content": rewritten},
            )
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(legacy.id), admin_user_id=7,
                    decision="accept",
                )
            self.assertEqual(ctx.exception.code, "CITATION_REQUIRED_FOR_EVIDENCE")
            db.expire(legacy)
            self.assertEqual(legacy.status, "pending", "拒绝不落终态")
            self.assertEqual(
                db.get(Question, 1).content, "气温为 -5°C，是否低于零度？",
                "题干零写入",
            )
            self.assertEqual(db.get(Question, 1).answer, "A", "答案零写入")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
            # 白名单内的排版变换（仅 `？`→`?`）无引用仍可提交。
            layout = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix",
                candidate={
                    **base,
                    "after": {"content": "气温为 -5°C，是否低于零度?"},
                },
                citations=[],
            )
            self.assertEqual(layout["errors"], [])
            self.assertTrue(layout["can_submit"])

    def test_accept_with_citations_allows_evidence_change_and_replaces_set(
        self,
    ) -> None:
        """带引用的答案变更不受 Q115 限制：接受后题目与正式引用一起更新
        （Q111/Q113 整组替换：旧依据退出、新依据落库）。"""

        with sqlite_session() as db:
            run_id = self._run(db)
            item1 = make_proposal(db, run_id, key="item-1", kind="factual_fix")
            first = ai_review.decide_proposal(
                db, item_id=int(item1.id), admin_user_id=7, decision="accept"
            )
            self.assertEqual(first.citations_copied, 1)
            # 第二候选：改答案 B，携带新 chunk 102 的证据。
            question = db.get(Question, 1)
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="batch-b",
                items=[{
                    "question_id": 1, "kind": "answer_fix",
                    "idempotency_key": "item-2", "summary": "改答案并换证据",
                    "citations": [{"chunk_id": 102, "excerpt": "电场强度与电势。"}],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"answer": "B"},
                    },
                }],
            )
            item2 = (
                db.query(AiProposalItem)
                .filter(AiProposalItem.run_id == run_id)
                .order_by(AiProposalItem.id.desc())
                .first()
            )
            second = ai_review.decide_proposal(
                db, item_id=int(item2.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(second.ok)
            self.assertEqual(second.applied_fields, ["answer"])
            self.assertEqual(second.citations_copied, 1, "新证据新增一行")
            self.assertEqual(second.citations_removed, 1, "旧答案的依据退出")
            self.assertEqual(db.get(Question, 1).answer, "B")
            rows = db.query(QuestionSourceCitation).all()
            self.assertEqual([r.chunk_id for r in rows], [102])

    def test_batch_evidence_violation_isolated_by_savepoint(self) -> None:
        """批量接受按 SAVEPOINT 逐项：无引用改答案的非法项失败且零写入、
        候选保持 pending，同批合法项照常落定。Q116 起改题干的非法项同样
        被逐项拦下 —— 批量入口不是"改题干事实"的旁路。"""

        with sqlite_session() as db:
            run_id = self._run(db, questions=2)
            legal = make_proposal(db, run_id, key="ok-1", question_id=2)
            illegal = self._insert_legacy_item(
                db, run_id, question_id=1, key="legacy-bad"
            )
            illegal_stem = self._insert_legacy_item(
                db, run_id, question_id=1, key="legacy-stem-bad",
                after={"content": "爱因斯坦质能方程 E=mc² 对应哪个选项？"},
            )
            stem_before = db.get(Question, 1).content
            result = ai_review.batch_decide(
                db, run_id=run_id,
                item_ids=[int(legal.id), int(illegal.id), int(illegal_stem.id)],
                admin_user_id=7, decision="accept",
            )
            self.assertEqual(result["accepted_count"], 1)
            self.assertEqual(result["failed_count"], 2)
            by_id = {r["item_id"]: r for r in result["results"]}
            self.assertTrue(by_id[int(legal.id)]["ok"])
            for bad_id in (int(illegal.id), int(illegal_stem.id)):
                self.assertFalse(by_id[bad_id]["ok"])
                self.assertEqual(
                    by_id[bad_id]["code"], "CITATION_REQUIRED_FOR_EVIDENCE"
                )
            db.expire(illegal)
            db.expire(illegal_stem)
            self.assertEqual(illegal.status, "pending", "非法项未被消耗")
            self.assertEqual(illegal_stem.status, "pending")
            self.assertEqual(db.get(Question, 1).answer, "A", "非法项零写入")
            self.assertEqual(db.get(Question, 1).content, stem_before, "题干零写入")
            self.assertEqual(
                db.query(QuestionSourceCitation)
                .filter_by(question_id=1).count(),
                0,
            )
            self.assertIn("（已修正）", db.get(Question, 2).content)
            self.assertEqual(
                db.query(QuestionSourceCitation)
                .filter_by(question_id=2).count(),
                1,
            )


if __name__ == "__main__":
    unittest.main()


class ChunkPreviewWindowTests(unittest.TestCase):
    """Q123：原文预览必须以摘录为中心，不能把摘录截在头部 200 字之外。"""

    def test_excerpt_beyond_head_is_included(self) -> None:
        content = "前" * 300 + "关键摘录句。" + "后" * 300
        preview = ai_review._chunk_preview(content, "关键摘录句。")
        self.assertIsNotNone(preview)
        self.assertIn("关键摘录句。", preview)
        # 窗口有界：不能因为摘录在尾部就返回整篇正文。
        self.assertLess(len(preview), 400)

    def test_window_marks_truncated_edges(self) -> None:
        content = "前" * 300 + "关键摘录句。" + "后" * 300
        preview = ai_review._chunk_preview(content, "关键摘录句。") or ""
        self.assertTrue(preview.startswith("…"))
        self.assertTrue(preview.endswith("…"))

    def test_head_is_returned_when_excerpt_is_at_the_start(self) -> None:
        content = "关键摘录句。" + "后" * 300
        preview = ai_review._chunk_preview(content, "关键摘录句。") or ""
        self.assertFalse(preview.startswith("…"))
        self.assertIn("关键摘录句。", preview)

    def test_falls_back_to_head_without_excerpt(self) -> None:
        content = "甲" * 500
        self.assertEqual(ai_review._chunk_preview(content, None), content[:200])
        self.assertEqual(ai_review._chunk_preview(content, ""), content[:200])

    def test_falls_back_to_head_when_excerpt_not_found(self) -> None:
        content = "乙" * 500
        self.assertEqual(ai_review._chunk_preview(content, "不存在的一句"), content[:200])

    def test_none_content_stays_none(self) -> None:
        self.assertIsNone(ai_review._chunk_preview(None, "任意摘录"))
