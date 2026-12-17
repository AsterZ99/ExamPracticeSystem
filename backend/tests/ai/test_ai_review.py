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
    AiProposalDeletion,
    AiProposalItem,
)
from app.models.attempt import Attempt
from app.models.bank_source_version import BankSourceVersion
from app.models.question import Question
from app.models.question_citation import QuestionSourceCitation
from app.models.source_chunk import SourceChunk
from app.services import ai_audit, ai_review
from app.services.ai_audit import ToolInputError, base_question_hash
from app.services.answers import is_correct_answer
from app.services.source_extract import LITERAL_HASH_ALGO, content_hash_of
from app.schemas.question import QuestionOut

from .fixtures import legacy_folded_hash, sqlite_session
from .test_ai_mcp_audit import BANK, TOKEN, run_id_of, seed_ready


def submit_format_fix(
    db, run_id: int, *, question_id: int = 1, key: str = "item-1",
    kind: str = "format_fix", risk_flags: list[str] | None = None,
    content_suffix: str = "（已修正）",
    excerpt: str = "牛顿第二定律 F=ma。",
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
            "citations": [{"chunk_id": 101, "excerpt": excerpt}],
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
            # Q125 夹具对齐：重写后的正文补上与题干同域的"牛顿第二定律"
            # 表述（原句与题目零词面重叠，会被 CITATION_IRRELEVANT 拒），
            # 保留"正文原地改写 → 摘录替换"的场景。
            chunk = db.get(SourceChunk, 101)
            chunk.content = (
                "新版原文：牛顿第二定律的另一表述："
                "合外力为零时物体保持匀速直线运动。"
            )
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
                    "citations": [{"chunk_id": 102, "excerpt": "合外力等于质量与加速度的乘积。"}],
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
        """Q113/Q121：无引用的非事实候选（接受/编辑后接受）保留原正式引用 ——
        不能因空引用集合把题目已有全部来源清空（第十七轮审计复现：
        removed=1、正式引用 1 → 0 行）。Q121 起无引用候选能动的只剩
        tags（题干任何改写都是证据变更），覆盖结构/语言与编辑后接受。"""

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

                    # 第二步：无 citation 的非事实候选（Q121 起无引用候选
                    # 只能改 tags —— 题干任何改写都被判证据变更）。
                    question = db.get(Question, 1)
                    ai_audit.submit_proposals(
                        db, run_id=run_id, token_id=TOKEN,
                        idempotency_key="batch-nocit",
                        items=[{
                            "question_id": 1, "kind": kind,
                            "idempotency_key": "item-nocit",
                            "summary": "仅标签整理",
                            "candidate": {
                                "base_question_hash": base_question_hash(question),
                                "after": {"tags": ["力学", "复习"]},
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
                        {"tags": ["复习"]}
                        if decision == "accept_edited" else None
                    )
                    second = ai_review.decide_proposal(
                        db, item_id=int(item2.id), admin_user_id=7,
                        decision=decision, edited_after=edited,
                    )
                    self.assertTrue(second.ok)
                    self.assertEqual(second.applied_fields, ["tags"])
                    self.assertEqual(second.citations_copied, 0)
                    self.assertEqual(second.citations_updated, 0)
                    self.assertEqual(second.citations_removed, 0, "不得删除旧来源")
                    rows = db.query(QuestionSourceCitation).all()
                    self.assertEqual(len(rows), 1, "原正式引用保留")
                    self.assertEqual(rows[0].chunk_id, 101)
                    view = ai_review.list_question_citations(db, question_id=1)
                    self.assertEqual([c["chunk_id"] for c in view["citations"]], [101])
                    expected_tags = (
                        ["复习"] if decision == "accept_edited"
                        else ["力学", "复习"]
                    )
                    self.assertEqual(db.get(Question, 1).tags, expected_tags)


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

    def test_citation_records_submit_time_literal_snapshot(self) -> None:
        """Q105（迁移 042）/Q123：提交时从**实际正文**现场取逐字哈希并入
        算法身份 —— 不复制 chunk 行的历史值（seed 夹具的 `content_hash`
        是占位旧值 `c0`），弱快照进不了新候选。"""

        with sqlite_session() as db:
            self._prepare(db)
            content = db.get(SourceChunk, 101).content
            citation = db.query(AiProposalCitation).one()
            self.assertEqual(citation.chunk_content_hash, content_hash_of(content))
            self.assertEqual(citation.chunk_content_hash_algo, LITERAL_HASH_ALGO)

    def _make_legacy_collision(self, db, item) -> str:
        """把候选快照改成 042 旧行形状：真实旧算法摘要 + 算法身份缺失，
        并确认它与当前正文的逐字哈希**同值**（Q123 的跨口径碰撞结构）。"""

        citation = (
            db.query(AiProposalCitation).filter_by(item_id=int(item.id)).one()
        )
        chunk = db.get(SourceChunk, 101)
        # 旧正文（全角 Ｆ＝ｍａ）与当前正文（半角 F=ma）只差宽度：旧口径
        # 折叠后恰好等于当前正文，于是旧裸摘要 == 新逐字摘要。
        legacy_digest = legacy_folded_hash("牛顿第二定律 Ｆ＝ｍａ。")
        self.assertEqual(
            legacy_digest,
            content_hash_of(chunk.content),
            "夹具必须命中跨口径同值：旧规范化摘要 == 新正文逐字摘要",
        )
        citation.chunk_content_hash = legacy_digest
        citation.chunk_content_hash_algo = None
        db.commit()
        return legacy_digest

    def _assert_refused_code(self, db, item, code: str) -> None:
        """接受被拒：指定错误码、保持 pending、零正式引用、题干不变。"""

        content_before = db.get(Question, 1).content
        with self.assertRaises(ToolInputError) as ctx:
            ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
        self.assertEqual(ctx.exception.code, code)
        db.expire(item)
        self.assertEqual(item.status, "pending", "拒绝不落终态")
        self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
        self.assertEqual(db.get(Question, 1).content, content_before)

    def test_legacy_folded_snapshot_refused_even_on_cross_algo_collision(self) -> None:
        """Q123（第二十六轮审计）：旧口径裸摘要与新逐字摘要**同值**时，
        仅凭字符串相等会误接受；算法身份缺失必须显式拒绝
        （CITATION_HASH_LEGACY）、保持 pending、零正式引用、题干不变。"""

        with sqlite_session() as db:
            _, item = self._prepare(db)
            self._make_legacy_collision(db, item)
            self._assert_refused_code(db, item, "CITATION_HASH_LEGACY")

    def test_legacy_folded_snapshot_refused_on_edited_and_batch(self) -> None:
        """Q123：编辑后接受同样拒绝；批量逐项失败（SAVEPOINT 回滚本项、
        accepted_count=0）—— 三条决策路径都不能用旧口径快照放行。"""

        with sqlite_session() as db:
            run_id, item = self._prepare(db)
            self._make_legacy_collision(db, item)
            content_before = db.get(Question, 1).content

            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=7,
                    decision="accept_edited",
                    edited_after={"content": content_before + "（编辑）"},
                )
            self.assertEqual(ctx.exception.code, "CITATION_HASH_LEGACY")

            batch = ai_review.batch_decide(
                db, run_id=run_id, item_ids=[int(item.id)],
                admin_user_id=7, decision="accept",
            )
            self.assertEqual(batch["accepted_count"], 0)
            self.assertEqual(batch["results"][0]["code"], "CITATION_HASH_LEGACY")
            db.expire(item)
            self.assertEqual(item.status, "pending")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
            self.assertEqual(db.get(Question, 1).content, content_before)

    def test_fresh_submit_takes_literal_snapshot_from_legacy_chunk(self) -> None:
        """Q123：chunk 行还留着旧口径哈希（未刷新的旧行）时，新提交不继承
        弱快照 —— 快照从实际正文取逐字哈希并带算法身份；正文未变，
        新口径引用正常接受。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            chunk = db.get(SourceChunk, 101)
            # 未刷新的旧行：正文未变，行上哈希仍是旧折叠口径产物。正文含
            # 全角 Ｆ＝ｍａ，旧口径折叠后是半角 F=ma —— 旧摘要与新正文的
            # 逐字摘要因此**不同**（若相同就证明不了"没有继承行上的值"）。
            chunk.content = "牛顿第二定律 Ｆ＝ｍａ。"
            chunk.content_hash = legacy_folded_hash(chunk.content)
            db.commit()
            self.assertNotEqual(
                chunk.content_hash, content_hash_of(chunk.content),
                "夹具前提：旧口径摘要必须与逐字摘要不同",
            )
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            item = make_proposal(
                db, run_id, key="item-q123-fresh",
                excerpt="牛顿第二定律 Ｆ＝ｍａ。",
            )

            citation = db.query(AiProposalCitation).one()
            self.assertEqual(
                citation.chunk_content_hash, content_hash_of(chunk.content),
                "快照必须取自实际正文的逐字哈希",
            )
            self.assertNotEqual(
                citation.chunk_content_hash, chunk.content_hash,
                "不得继承 chunk 行上的旧口径哈希",
            )
            self.assertEqual(citation.chunk_content_hash_algo, LITERAL_HASH_ALGO)

            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(outcome.citations_copied, 1)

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
                        "citations": [{"chunk_id": 102, "excerpt": "合外力等于质量与加速度的乘积。"}],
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
        值相等视为未变。Q116 起题干也是潜在事实字段；Q121 起题干**任何**
        改写（含宽度折叠/空白/句读装饰）都是证据变更 —— 无引用候选能改
        的只剩 tags。"""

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
                # Q121：题干任何改写都是证据变更 —— 句末句读的追加/删除、
                # 宽度折叠（`1`→`１`）都不再有无引用的排版豁免。
                {"content": question.content + "。"},
                {"content": question.content.replace("？", "")},
                {"content": question.content.replace("1", "１")},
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
            # 放行：值未变的 answer；tags（纯展示字段）。Q121 起排版豁免
            # 整体移除 —— 题干任何改写（含宽度折叠/空白/句读装饰）都要求
            # citation，无引用候选能改的只剩 tags。
            for allowed_after in (
                {"answer": "A"},
                {"tags": ["力学"]},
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
        普通 accept 路径同样被拦。Q116 起题干事实改写走同一判定，Q121
        起题干**任何**改写（含排版）都按证据变更处理。"""

        with sqlite_session() as db:
            run_id = self._run(db)
            question = db.get(Question, 1)
            original_content = question.content
            # 无引用的 tags 候选（合法暂存，Q121 起无引用只能改到这个
            # 程度 —— 题干任何改写都要求 citation）。
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="batch-nocit",
                items=[{
                    "question_id": 1, "kind": "format_fix",
                    "idempotency_key": "item-nocit", "summary": "无引用标签候选",
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"tags": ["力学"]},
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
            # 原载荷（tags）接受仍可 —— Q113 的无引用语义保留。
            accepted = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(accepted.ok)
            self.assertEqual(accepted.applied_fields, ["tags"])
            self.assertEqual(accepted.citations_copied, 0)
            self.assertEqual(db.get(Question, 1).tags, ["力学"])
            self.assertEqual(db.get(Question, 1).content, original_content)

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

    def test_literal_stem_rewrites_require_citations_zero_write(self) -> None:
        """第二十四轮审计 Q121（SQLite 车道）：引号内被考察的字面量不是
        排版 —— 删句号、删问号、删空白、宽度折叠（`Ａ`→`A`）都改变题目
        要问的对象。白名单整体移除后四类无引用改写全线被拒；拒绝发生在
        改题之前（题干、答案、候选终态与正式引用零部分写入），带引用的
        同一改写仍可提交（正例）。"""

        rewritten_sentence = "字符串“好”共有两个字符。"
        literals = (
            ("字符串“好。”共有两个字符。", rewritten_sentence),
            ("字符串“好？”共有两个字符。", rewritten_sentence),
            ("字符串“a b”共有三个字符。", "字符串“ab”共有三个字符。"),
            ("字符串“Ａ”是单个字符。", "字符串“A”是单个字符。"),
        )
        with sqlite_session() as db:
            run_id = self._run(db, questions=2)
            question = db.get(Question, 1)
            for before, after in literals:
                with self.subTest(before=before, after=after):
                    question.content = before
                    db.commit()
                    question = db.get(Question, 1)
                    base = {"base_question_hash": base_question_hash(question)}
                    result = ai_audit.validate_candidate(
                        db, run_id=run_id, token_id=TOKEN, question_id=1,
                        kind="format_fix",
                        candidate={**base, "after": {"content": after}},
                        citations=[],
                    )
                    self.assertFalse(result["can_submit"])
                    self.assertIn(
                        "CITATION_REQUIRED_FOR_EVIDENCE",
                        {e["code"] for e in result["errors"]},
                    )
            # 句号路径：提交侧整项拒绝、不落暂存区。
            question = db.get(Question, 1)
            question.content = "字符串“好。”共有两个字符。"
            db.commit()
            question = db.get(Question, 1)
            base = {"base_question_hash": base_question_hash(question)}
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="q121-bad",
                items=[{
                    "idempotency_key": "q121-bad-item", "question_id": 1,
                    "kind": "format_fix", "citations": [],
                    "candidate": {
                        **base, "after": {"content": rewritten_sentence},
                    },
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"],
                "CITATION_REQUIRED_FOR_EVIDENCE",
            )
            # 审批侧：旧候选普通 accept 与 accept_edited（最终载荷）都被拦。
            legacy = self._insert_legacy_item(
                db, run_id, question_id=1, key="legacy-q121",
                after={"content": rewritten_sentence},
            )
            for decision, edited in (
                ("accept", None),
                ("accept_edited", {"content": rewritten_sentence}),
            ):
                with self.subTest(decision=decision):
                    with self.assertRaises(ToolInputError) as ctx:
                        ai_review.decide_proposal(
                            db, item_id=int(legacy.id), admin_user_id=7,
                            decision=decision, edited_after=edited,
                        )
                    self.assertEqual(
                        ctx.exception.code, "CITATION_REQUIRED_FOR_EVIDENCE"
                    )
                    db.expire(legacy)
                    self.assertEqual(legacy.status, "pending", "拒绝不落终态")
            # 批量接受：非法项按 SAVEPOINT 隔离，合法项照常落定。
            legal = make_proposal(db, run_id, key="q121-ok", question_id=2)
            decided = ai_review.batch_decide(
                db, run_id=run_id,
                item_ids=[int(legal.id), int(legacy.id)],
                admin_user_id=7, decision="accept",
            )
            self.assertEqual(decided["accepted_count"], 1)
            self.assertEqual(decided["failed_count"], 1)
            by_id = {r["item_id"]: r for r in decided["results"]}
            self.assertEqual(
                by_id[int(legacy.id)]["code"], "CITATION_REQUIRED_FOR_EVIDENCE"
            )
            db.expire(legacy)
            self.assertEqual(legacy.status, "pending")
            self.assertEqual(
                db.get(Question, 1).content, "字符串“好。”共有两个字符。",
                "题干零写入",
            )
            self.assertEqual(db.get(Question, 1).answer, "A", "答案零写入")
            self.assertEqual(
                db.query(QuestionSourceCitation)
                .filter_by(question_id=1).count(),
                0,
            )
            self.assertIn("（已修正）", db.get(Question, 2).content)
            # 正例：携带引用的同一改写可以提交（证据随候选携带）。
            question = db.get(Question, 1)
            base = {"base_question_hash": base_question_hash(question)}
            with_citation = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="factual_fix",
                candidate={
                    **base, "after": {"content": rewritten_sentence},
                },
                citations=[{"chunk_id": 101, "excerpt": "牛顿第二定律 F=ma。"}],
            )
            self.assertEqual(with_citation["errors"], [])
            self.assertTrue(with_citation["can_submit"])

    def test_minus_sign_stem_rewrite_without_citations_rejected(self) -> None:
        """第二十轮审计 Q117 复现（SQLite 车道）：题干为"气温为 -5°C，
        是否低于零度？"时，无引用候选把负号删掉改成 "气温为 5°C..."
        在提交侧与审批侧都被拒；拒绝发生在改题之前 —— 题干、答案、
        候选终态与正式引用零部分写入。Q121 起排版豁免整体移除 ——
        无引用候选能改的只剩 tags。"""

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
            # Q121：排版豁免整体移除 —— 删除句末全角 `？` 的无引用改写
            # 同样被拒，旧"排版放行面"不复存在。
            layout = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix",
                candidate={
                    **base,
                    "after": {"content": "气温为 -5°C，是否低于零度"},
                },
                citations=[],
            )
            self.assertFalse(layout["can_submit"])
            self.assertIn(
                "CITATION_REQUIRED_FOR_EVIDENCE",
                {e["code"] for e in layout["errors"]},
            )

    def test_factorial_stem_rewrite_without_citations_rejected(self) -> None:
        """第二十一轮审计 Q118 复现（SQLite 车道）：题干"求 (5)! 的值。"
        时，无引用候选把阶乘符号删掉改成 "求 (5) 的值。" 在提交侧与审批
        侧都被拒；拒绝发生在改题之前 —— 题干、答案、候选终态与正式引用
        零部分写入。Q121 起排版豁免整体移除 —— 无引用候选能改的只剩
        tags。"""

        with sqlite_session() as db:
            run_id = self._run(db)
            question = db.get(Question, 1)
            question.content = "求 (5)! 的值。"
            db.commit()
            question = db.get(Question, 1)
            base = {"base_question_hash": base_question_hash(question)}
            rewritten = "求 (5) 的值。"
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
                db, run_id=run_id, token_id=TOKEN, idempotency_key="q118-bad",
                items=[{
                    "idempotency_key": "q118-bad-item", "question_id": 1,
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
                db, run_id, question_id=1, key="legacy-q118",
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
                db.get(Question, 1).content, "求 (5)! 的值。", "题干零写入",
            )
            self.assertEqual(db.get(Question, 1).answer, "A", "答案零写入")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
            # Q121：排版豁免整体移除 —— 删空白/句号的折叠同样被拒，
            # 旧"排版放行面"不复存在。
            layout = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix",
                candidate={
                    **base,
                    "after": {"content": "求(5)!的值"},
                },
                citations=[],
            )
            self.assertFalse(layout["can_submit"])
            self.assertIn(
                "CITATION_REQUIRED_FOR_EVIDENCE",
                {e["code"] for e in layout["errors"]},
            )

    def test_regex_quantifier_and_negation_stem_rewrites_rejected(self) -> None:
        """第二十二轮审计 Q119 复现（SQLite 车道）：`(a)?` 的正则量词与
        `!(x)` 的前置否定都承载表达式语义，无引用候选删除 `?`/`!` 在提交侧
        与审批侧都被拒 —— 拒绝发生在改题之前（题干、答案、候选终态与正式
        引用零部分写入）。Q121 起排版豁免整体移除 —— 表达式碎片周身的
        空白/句读折叠同样要求引用。"""

        with sqlite_session() as db:
            run_id = self._run(db, questions=2)
            # a) 正则量词 `(a)?`：删除 `?` 把可选分组变成必选 —— 必须拒绝。
            question = db.get(Question, 1)
            question.content = "正则表达式 (a)? 可以匹配空串吗？"
            db.commit()
            question = db.get(Question, 1)
            base = {"base_question_hash": base_question_hash(question)}
            rewritten = "正则表达式 (a) 可以匹配空串吗？"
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
                db, run_id=run_id, token_id=TOKEN, idempotency_key="q119-bad",
                items=[{
                    "idempotency_key": "q119-bad-item", "question_id": 1,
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
                db, run_id, question_id=1, key="legacy-q119",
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
                db.get(Question, 1).content, "正则表达式 (a)? 可以匹配空串吗？",
                "题干零写入",
            )
            self.assertEqual(db.get(Question, 1).answer, "A", "答案零写入")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
            # b) 前置否定 `!(x)`：删除 `!` 改变逻辑含义 —— 同样被拒。
            question2 = db.get(Question, 2)
            question2.content = "判断 !(x) 是否为真。"
            db.commit()
            question2 = db.get(Question, 2)
            base2 = {"base_question_hash": base_question_hash(question2)}
            result2 = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=2,
                kind="format_fix",
                candidate={
                    **base2, "after": {"content": "判断 (x) 是否为真。"},
                },
                citations=[],
            )
            self.assertFalse(result2["can_submit"])
            self.assertIn(
                "CITATION_REQUIRED_FOR_EVIDENCE",
                {e["code"] for e in result2["errors"]},
            )
            # c) 表达式碎片周身/全角句末括注的排版折叠：Q121 起白名单整体
            #    移除，删空白与删除句末 `？` 的无引用改写同样被拒。
            layout = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix",
                candidate={
                    **base,
                    "after": {"content": "正则表达式(a)?可以匹配空串吗"},
                },
                citations=[],
            )
            self.assertFalse(layout["can_submit"])
            question2 = db.get(Question, 2)
            question2.content = "判断 !(x) 是否为真（已核验）？"
            db.commit()
            question2 = db.get(Question, 2)
            base2 = {"base_question_hash": base_question_hash(question2)}
            layout2 = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=2,
                kind="format_fix",
                candidate={
                    **base2,
                    "after": {"content": "判断!(x)是否为真（已核验）"},
                },
                citations=[],
            )
            self.assertFalse(layout2["can_submit"])
            for result in (layout, layout2):
                self.assertIn(
                    "CITATION_REQUIRED_FOR_EVIDENCE",
                    {e["code"] for e in result["errors"]},
                )

    def test_cjk_char_regex_quantifier_stem_rewrite_rejected(self) -> None:
        """第二十三轮审计 Q120 复现（SQLite 车道）：汉字在正则里也是普通
        字符（`re.fullmatch('汉?','')` 命中而 `'汉'` 不命中），CJK 左邻
        不再是 ASCII `?`/`!` 的断句依据 —— 无引用候选删除 `汉?` 的量词
        改成 `汉` 在提交、批量、旧候选 accept 与 accept_edited 四态都被
        拒；拒绝发生在改题之前（题干、答案、候选终态与正式引用零部分
        写入）。Q121 起排版豁免整体移除 —— 全角 `？` 删除的无引用改写
        同样被拒。"""

        with sqlite_session() as db:
            run_id = self._run(db)
            question = db.get(Question, 1)
            question.content = "正则表达式 汉? 可以匹配空串吗？"
            db.commit()
            question = db.get(Question, 1)
            base = {"base_question_hash": base_question_hash(question)}
            rewritten = "正则表达式 汉 可以匹配空串吗？"
            # 提交侧：validate 与 submit（批量）同源拒绝。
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
                db, run_id=run_id, token_id=TOKEN, idempotency_key="q120-bad",
                items=[{
                    "idempotency_key": "q120-bad-item", "question_id": 1,
                    "kind": "format_fix", "citations": [],
                    "candidate": {**base, "after": {"content": rewritten}},
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"],
                "CITATION_REQUIRED_FOR_EVIDENCE",
            )
            # 审批侧：提交侧防线之前落库的旧候选，普通 accept 与
            # accept_edited 都被拦，候选不落终态。
            legacy = self._insert_legacy_item(
                db, run_id, question_id=1, key="legacy-q120",
                after={"content": rewritten},
            )
            for decision, edited in (
                ("accept", None),
                ("accept_edited", {"content": rewritten}),
            ):
                with self.subTest(decision=decision):
                    with self.assertRaises(ToolInputError) as ctx:
                        ai_review.decide_proposal(
                            db, item_id=int(legacy.id), admin_user_id=7,
                            decision=decision, edited_after=edited,
                        )
                    self.assertEqual(
                        ctx.exception.code, "CITATION_REQUIRED_FOR_EVIDENCE"
                    )
                    db.expire(legacy)
                    self.assertEqual(legacy.status, "pending", "拒绝不落终态")
            self.assertEqual(
                db.get(Question, 1).content, "正则表达式 汉? 可以匹配空串吗？",
                "题干零写入",
            )
            self.assertEqual(db.get(Question, 1).answer, "A", "答案零写入")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
            # Q121：排版豁免整体移除 —— 真实中文句末的全角 `？` 删除
            # 同样被拒（旧"正例"翻转）。
            layout = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="format_fix",
                candidate={
                    **base,
                    "after": {"content": "正则表达式 汉? 可以匹配空串吗"},
                },
                citations=[],
            )
            self.assertFalse(layout["can_submit"])
            self.assertIn(
                "CITATION_REQUIRED_FOR_EVIDENCE",
                {e["code"] for e in layout["errors"]},
            )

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
                    "citations": [{"chunk_id": 102, "excerpt": "合外力等于质量与加速度的乘积。"}],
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


class DeleteProposalTests(unittest.TestCase):
    def test_delete_pending_proposal_removes_row_and_writes_trace(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(db, token_id=TOKEN, bank_id=BANK, page_size=10)["run_id"]
            item = make_proposal(db, run_id, key="item-del")
            item_id = int(item.id)
            item_run_id = int(item.run_id)
            item_question_id = int(item.question_id)
            result = ai_review.delete_proposal(db, item_id=item_id, admin_user_id=42)
            self.assertTrue(result["ok"])
            self.assertIsNone(db.get(AiProposalItem, item_id))

            traces = db.query(AiProposalDeletion).filter_by(item_id=item_id).all()
            self.assertEqual(len(traces), 1, "删除必须留下且只留下一条留痕")
            trace = traces[0]
            # 操作人：本次删除必须可追溯到发起删除的管理员。
            self.assertEqual(int(trace.admin_user_id), 42)
            self.assertEqual(result["deletion_id"], int(trace.id))
            # 被删候选的标识。
            self.assertEqual(int(trace.run_id), item_run_id)
            self.assertEqual(int(trace.question_id), item_question_id)
            self.assertEqual(trace.kind, "format_fix")
            self.assertEqual(trace.status, "pending")
            # 删除时间与被删内容（含引用快照）都已固化。
            self.assertIsNotNone(trace.deleted_at)
            self.assertIsNotNone(trace.base_question_hash)
            self.assertIsNotNone(trace.agent_idempotency_key)
            self.assertIsNotNone(trace.after_payload)
            self.assertIn("content", trace.after_payload)
            self.assertEqual(len(trace.citations or []), 1, "暂存引用快照随留痕保留")

    def test_delete_rejects_reviewed_proposal_without_trace(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(db, token_id=TOKEN, bank_id=BANK, page_size=10)["run_id"]
            item = make_proposal(db, run_id, key="item-del2")
            item.status = "accepted"
            db.commit()
            before = db.query(AiProposalDeletion).count()
            with self.assertRaises(ToolInputError):
                ai_review.delete_proposal(db, item_id=int(item.id), admin_user_id=1)
            self.assertEqual(db.query(AiProposalDeletion).count(), before, "拒绝时不得写留痕")
            self.assertIsNotNone(db.get(AiProposalItem, int(item.id)))

    def test_delete_missing_proposal_rejected_without_trace(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            before = db.query(AiProposalDeletion).count()
            with self.assertRaises(ToolInputError):
                ai_review.delete_proposal(db, item_id=999999, admin_user_id=1)
            self.assertEqual(db.query(AiProposalDeletion).count(), before, "不存在时不得写留痕")

    def test_trace_write_failure_rolls_back_deletion(self) -> None:
        """留痕写不进去时删除必须整体回滚（不得出现"删了但没记"）。"""

        from sqlalchemy import event

        def _boom(mapper, connection, target) -> None:  # noqa: ANN001 - 事件签名
            raise RuntimeError("audit write failed")

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(db, token_id=TOKEN, bank_id=BANK, page_size=10)["run_id"]
            item = make_proposal(db, run_id, key="item-del-atomic")
            item_id = int(item.id)
            # 在留痕行 INSERT 的 flush 阶段强制抛错：删除与留痕同事务，必须一起回滚。
            event.listen(AiProposalDeletion, "before_insert", _boom)
            try:
                with self.assertRaises(RuntimeError):
                    ai_review.delete_proposal(db, item_id=item_id, admin_user_id=1)
            finally:
                event.remove(AiProposalDeletion, "before_insert", _boom)
            db.rollback()
            self.assertIsNotNone(
                db.get(AiProposalItem, item_id), "留痕失败时删除必须回滚"
            )
            self.assertEqual(
                db.query(AiProposalDeletion).filter_by(item_id=item_id).count(), 0
            )

class WithdrawProposalTests(unittest.TestCase):
    def test_withdraw_pending_proposal_removes_row(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(db, token_id=TOKEN, bank_id=BANK, page_size=10)["run_id"]
            item = make_proposal(db, run_id, key="item-withdraw")
            item_id = int(item.id)
            result = ai_audit.withdraw_proposal(db, run_id=run_id, token_id=TOKEN, item_id=item_id)
            self.assertTrue(result["ok"])
            self.assertIsNone(db.get(AiProposalItem, item_id))

    def test_withdraw_rejects_other_run(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=2)
            run_id = ai_audit.start_run(db, token_id=TOKEN, bank_id=BANK, page_size=10)["run_id"]
            other_run = ai_audit.start_run(db, token_id=TOKEN, bank_id=BANK, page_size=10)["run_id"]
            item = make_proposal(db, other_run, key="item-other")
            with self.assertRaises(ToolInputError):
                ai_audit.withdraw_proposal(db, run_id=run_id, token_id=TOKEN, item_id=int(item.id))


if __name__ == "__main__":
    unittest.main()


class ChunkPreviewWindowTests(unittest.TestCase):
    """Q129：原文预览必须以摘录为中心，不能把摘录截在头部 200 字之外。"""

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


class CitationRelevanceTests(unittest.TestCase):
    """Q125：引用相关性最低判据 —— 提交与审批两层共用
    `citation_relevance_issue`（与 `_excerpt_issue` 同一共享模式），
    摘录逐字正确但与题目明显无关（张冠李戴）以 CITATION_IRRELEVANT
    结构化拒绝，拒绝零部分写入。"""

    def _seed_chunk(self, db, chunk_id: int, content: str) -> None:
        db.add(
            SourceChunk(
                id=chunk_id, source_version_id=11, ordinal=chunk_id - 100,
                content=content, content_hash=f"c{chunk_id}",
                locator={"page": chunk_id - 99}, char_count=len(content),
            )
        )
        db.commit()

    def test_irrelevant_excerpt_rejected_at_submission_zero_write(self) -> None:
        """Q125 复现（地理摘录给生物题背书）：提交侧 CITATION_IRRELEVANT、
        不落暂存区，题目与正式引用零部分写入。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2)
            self._seed_chunk(db, 103, "中华人民共和国的首都是北京。")
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            question = db.get(Question, 2)
            question.content = "海龟是哺乳动物吗？"
            question.options = {"A": "是", "B": "不是"}
            question.answer = "A"
            db.commit()
            question = db.get(Question, 2)
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="batch-geo",
                items=[{
                    "question_id": 2, "kind": "factual_fix",
                    "idempotency_key": "item-geo", "summary": "张冠李戴",
                    "citations": [{
                        "chunk_id": 103,
                        "excerpt": "中华人民共和国的首都是北京。",
                    }],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"answer": "B"},
                    },
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"], "CITATION_IRRELEVANT"
            )
            # 零部分写入：候选未落库、题目未动、正式引用没有行。
            self.assertEqual(db.query(AiProposalItem).count(), 0)
            self.assertEqual(db.get(Question, 2).content, "海龟是哺乳动物吗？")
            self.assertEqual(db.get(Question, 2).answer, "A")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)

    def test_irrelevant_citation_rejected_at_accept_pending_zero_write(self) -> None:
        """反向（生物摘录给物理题背书）在审批侧同样拒绝：候选保持
        pending、题目与正式引用零部分写入 —— 提交侧防线之前落库的旧候选
        也拦（两层同源，同一判定函数）。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            self._seed_chunk(db, 104, "海龟是海洋爬行动物，用肺呼吸。")
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            batch = AiProposalBatch(
                run_id=run_id, token_id=TOKEN,
                idempotency_key="legacy-batch-bio", item_count=1,
            )
            db.add(batch)
            db.flush()
            item = AiProposalItem(
                batch_id=int(batch.id), run_id=run_id, bank_id=BANK,
                question_id=1, kind="format_fix",
                base_question_hash=base_question_hash(db.get(Question, 1)),
                after_payload={"answer": "B"}, risk_flags=[],
                agent_idempotency_key="legacy-bio", status="pending",
                validation_result={},
            )
            db.add(item)
            db.flush()
            db.add(
                AiProposalCitation(
                    item_id=int(item.id), chunk_id=104, source_version_id=11,
                    ordinal=0, excerpt="海龟是海洋爬行动物，用肺呼吸。",
                    chunk_content_hash=content_hash_of("海龟是海洋爬行动物，用肺呼吸。"),
                    chunk_content_hash_algo=LITERAL_HASH_ALGO,
                )
            )
            db.commit()
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=7, decision="accept"
                )
            self.assertEqual(ctx.exception.code, "CITATION_IRRELEVANT")
            db.expire(item)
            self.assertEqual(item.status, "pending", "审批拒绝不落终态")
            self.assertEqual(db.get(Question, 1).answer, "A", "答案零写入")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)

    def test_chunk_body_overlap_keeps_citation_with_sparse_excerpt(self) -> None:
        """判据按「摘录 ∪ chunk 正文」并集比较（保守设计）：摘录窗口本身
        与题干用词不同、但所属 chunk 同域时放行 —— 只拦"摘录与其正文对
        题目都零重叠"的明显无关。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            self._seed_chunk(
                db, 105,
                "牛顿第二定律的常用推论：合外力为零时物体保持匀速直线运动。",
            )
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            question = db.get(Question, 1)
            result = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="factual_fix",
                candidate={
                    "base_question_hash": base_question_hash(question),
                    "after": {"answer": "B"},
                },
                citations=[{
                    "chunk_id": 105,
                    "excerpt": "合外力为零时物体保持匀速直线运动。",
                }],
            )
            self.assertTrue(result["can_submit"], result["errors"])

    def test_relevance_skipped_when_subject_has_no_fragments(self) -> None:
        """主题文本没有可比较片段时**不判定**（比较素材不足，保守放行）。"""

        self.assertIsNone(
            ai_audit.citation_relevance_issue(
                "？？？", ("中华人民共和国的首都是北京。",)
            )
        )

    def test_cross_script_citation_stages_without_relevance_judgement(self) -> None:
        """Q125 复验（跨脚本放行）：中文题干/中文选项引用英文原文块 ——
        主题与证据分属不同书写系统时跳过相关性判定（词面 bigram 跨脚本
        不可比），候选正常暂存，不误伤「中文题干引用英文原文」的题型；
        暂存阶段题目与正式引用仍零写入。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2)
            self._seed_chunk(
                db, 106,
                "The author left his hometown to find work in the city.",
            )
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            question = db.get(Question, 2)
            question.content = "海龟是哺乳动物吗？"
            question.options = {"A": "是", "B": "不是"}
            question.answer = "A"
            db.commit()
            question = db.get(Question, 2)
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN,
                idempotency_key="batch-cross-script",
                items=[{
                    "question_id": 2, "kind": "factual_fix",
                    "idempotency_key": "item-cross-script", "summary": "跨脚本引用",
                    "citations": [{
                        "chunk_id": 106,
                        "excerpt": (
                            "The author left his hometown to find work "
                            "in the city."
                        ),
                    }],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"answer": "B"},
                    },
                }],
            )
            self.assertEqual(batch["staged_count"], 1, batch["results"])
            staged = db.query(AiProposalItem).one()
            self.assertEqual(staged.after_payload, {"answer": "B"})
            # 暂存阶段零正式写入：题目未动、正式引用没有行。
            self.assertEqual(db.get(Question, 2).answer, "A")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)

    def test_english_irrelevant_citation_rejected_after_stopword_filter(self) -> None:
        """Q125 复验（英文×英文仍拦截）：题干与无关原文只共享 `the` 一类
        虚词，虚词过滤后内容片段零重叠 ⇒ CITATION_IRRELEVANT，候选未落库、
        题目与正式引用零部分写入 —— 脚本门控只跳过跨脚本，未把英文场景
        整体放空。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2)
            self._seed_chunk(db, 107, "The Senate passed the bill yesterday.")
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            question = db.get(Question, 2)
            question.content = "What is the boiling point of water?"
            question.options = {"A": "100°C", "B": "0°C"}
            question.answer = "A"
            db.commit()
            question = db.get(Question, 2)
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN,
                idempotency_key="batch-en-irrelevant",
                items=[{
                    "question_id": 2, "kind": "factual_fix",
                    "idempotency_key": "item-en-irrelevant", "summary": "英文张冠李戴",
                    "citations": [{
                        "chunk_id": 107,
                        "excerpt": "The Senate passed the bill yesterday.",
                    }],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"answer": "B"},
                    },
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"], "CITATION_IRRELEVANT"
            )
            # 零部分写入：候选未落库、题目未动、正式引用没有行。
            self.assertEqual(db.query(AiProposalItem).count(), 0)
            self.assertEqual(
                db.get(Question, 2).content,
                "What is the boiling point of water?",
            )
            self.assertEqual(db.get(Question, 2).answer, "A")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)

    def test_english_relevant_citation_still_stages(self) -> None:
        """Q125 复验（虚词过滤不误杀）：英文题干引用英文同域原文（共享
        内容词 `water`/`100`）照常暂存 —— 过滤只剔除 the/is/of 等结构
        虚词，不把英文合法引用放空。"""

        with sqlite_session() as db:
            seed_ready(db, questions=2)
            self._seed_chunk(
                db, 108,
                "Pure water boils at 100 degrees Celsius at standard pressure.",
            )
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            question = db.get(Question, 2)
            question.content = "What is the boiling point of water?"
            question.options = {"A": "100°C", "B": "0°C"}
            question.answer = "A"
            db.commit()
            question = db.get(Question, 2)
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN,
                idempotency_key="batch-en-relevant",
                items=[{
                    "question_id": 2, "kind": "factual_fix",
                    "idempotency_key": "item-en-relevant", "summary": "英文同域引用",
                    "citations": [{
                        "chunk_id": 108,
                        "excerpt": (
                            "Pure water boils at 100 degrees Celsius "
                            "at standard pressure."
                        ),
                    }],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"answer": "B"},
                    },
                }],
            )
            self.assertEqual(batch["staged_count"], 1, batch["results"])
            staged = db.query(AiProposalItem).one()
            self.assertEqual(staged.after_payload, {"answer": "B"})
            # 暂存阶段零正式写入：题目未动、正式引用没有行。
            self.assertEqual(db.get(Question, 2).answer, "A")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)


class OptionsWriteShapeTests(unittest.TestCase):
    """Q126：options 写入侧同时接受 list 与 dict —— list 按下标映射为
    字母键参与校验，落库保持提交形态；读取侧（get_audit_page）恒返回
    题库存储形态（现网 list）。"""

    def test_list_options_candidate_stages_and_keeps_list_shape(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            question = db.get(Question, 1)
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="batch-opts",
                items=[{
                    "question_id": 1, "kind": "factual_fix",
                    "idempotency_key": "item-opts", "summary": "list 形态选项",
                    "citations": [{"chunk_id": 101, "excerpt": "牛顿第二定律 F=ma。"}],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"options": ["北京", "上海"], "answer": "北京"},
                    },
                }],
            )
            self.assertEqual(batch["staged_count"], 1, batch["results"])
            item = (
                db.query(AiProposalItem)
                .order_by(AiProposalItem.id.desc())
                .first()
            )
            # 落库保持提交形态：list 原样存储，不悄悄转成 dict。
            self.assertEqual(item.after_payload["options"], ["北京", "上海"])
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(outcome.ok, outcome.message)
            accepted = db.get(Question, 1)
            self.assertEqual(accepted.options, ["北京", "上海"])
            self.assertEqual(accepted.answer, "北京")

    def test_list_options_structural_error_is_located_by_index(self) -> None:
        """list 形态的非字符串元素在两层同源的结构校验里报
        AFTER_FIELD_STRUCTURE_INVALID，且按下标定位。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = ai_audit.start_run(
                db, token_id=TOKEN, bank_id=BANK, page_size=10
            )["run_id"]
            question = db.get(Question, 1)
            result = ai_audit.validate_candidate(
                db, run_id=run_id, token_id=TOKEN, question_id=1,
                kind="factual_fix",
                candidate={
                    "base_question_hash": base_question_hash(question),
                    "after": {"options": ["北京", 2], "answer": "北京"},
                },
                citations=[{"chunk_id": 101, "excerpt": "牛顿第二定律 F=ma。"}],
            )
            self.assertFalse(result["can_submit"])
            self.assertIn(
                "AFTER_FIELD_STRUCTURE_INVALID",
                {e["code"] for e in result["errors"]},
            )


class FormalChoiceContractTests(unittest.TestCase):
    """Q136：AI 接受的候选必须落成主系统正式选择题契约。

    字母答案只是输入形式：正式库里的单选答案是**选项原文**、多选是
    **选项原文的 JSON 数组**；dict 选项必须转成**文本数组**。否则学生
    提交正确作答会被判错，或题目读取直接 500。
    """

    def _prepare(self, db, *, qtype: str, options, answer: str) -> None:
        question = db.get(Question, 1)
        question.type = qtype
        question.content = "牛顿第二定律的公式是什么？"
        question.options = options
        question.answer = answer
        question.explanation = None
        db.commit()

    def _submit(self, db, run_id: int, after: dict, *, kind="answer_fix", citations=None):
        question = db.get(Question, 1)
        if citations is None:
            citations = [{"chunk_id": 101, "excerpt": "牛顿第二定律 F=ma。"}]
        batch = ai_audit.submit_proposals(
            db, run_id=run_id, token_id=TOKEN, idempotency_key="q136-batch",
            items=[{
                "idempotency_key": "q136-item", "question_id": 1, "kind": kind,
                "citations": citations,
                "candidate": {
                    "base_question_hash": base_question_hash(question),
                    "after": after,
                },
            }],
        )
        self.assertEqual(batch["staged_count"], 1, batch["results"])
        return (
            db.query(AiProposalItem)
            .filter(AiProposalItem.question_id == 1)
            .order_by(AiProposalItem.id.desc())
            .first()
        )

    def _submit_and_accept(self, db, run_id: int, after: dict, *, kind="answer_fix",
                           citations=None):
        item = self._submit(db, run_id, after, kind=kind, citations=citations)
        return ai_review.decide_proposal(
            db, item_id=int(item.id), admin_user_id=7, decision="accept"
        )

    def test_single_letter_answer_is_written_as_option_text(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._prepare(db, qtype="single", options=["E=mc^2", "F=ma"], answer="E=mc^2")
            outcome = self._submit_and_accept(db, run_id, {"answer": "B"})
            self.assertTrue(outcome.ok)
            question = db.get(Question, 1)
            self.assertEqual(question.options, ["E=mc^2", "F=ma"])
            self.assertEqual(question.answer, "F=ma")
            # 消费端：学生提交选项原文必须判对，字母答案不会漏进正式题。
            self.assertTrue(is_correct_answer("F=ma", question.answer, question.type))
            self.assertFalse(is_correct_answer("E=mc^2", question.answer, question.type))
            QuestionOut.model_validate(question)  # 读取契约不炸

    def test_dict_options_are_written_as_text_array(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._prepare(db, qtype="single", options=["E=mc^2", "F=ma"], answer="E=mc^2")
            outcome = self._submit_and_accept(
                db, run_id,
                {"options": {"A": "E=mc^2", "B": "F=ma"}, "answer": "B"},
            )
            self.assertTrue(outcome.ok)
            question = db.get(Question, 1)
            self.assertEqual(question.options, ["E=mc^2", "F=ma"])
            self.assertEqual(question.answer, "F=ma")
            # 读取端按正式契约序列化（此前 dict 会让 QuestionOut 500）。
            out = QuestionOut.model_validate(question)
            self.assertEqual(out.options, ["E=mc^2", "F=ma"])

    def test_multiple_letters_become_json_text_array(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._prepare(
                db, qtype="multiple",
                options=["F=ma", "E=mc^2", "W=Fs"], answer='["E=mc^2"]',
            )
            outcome = self._submit_and_accept(db, run_id, {"answer": "AC"})
            self.assertTrue(outcome.ok)
            question = db.get(Question, 1)
            self.assertEqual(question.answer, '["F=ma", "W=Fs"]')
            self.assertTrue(
                is_correct_answer(["F=ma", "W=Fs"], question.answer, "multiple")
            )
            self.assertFalse(
                is_correct_answer(["E=mc^2"], question.answer, "multiple")
            )

    def test_accept_edited_is_normalized_too(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._prepare(db, qtype="single", options=["E=mc^2", "F=ma"], answer="E=mc^2")
            question = db.get(Question, 1)
            ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="q136-edited",
                items=[{
                    "idempotency_key": "q136-edited-item", "question_id": 1,
                    "kind": "answer_fix",
                    "citations": [{"chunk_id": 101, "excerpt": "牛顿第二定律 F=ma。"}],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"answer": "E=mc^2"},
                    },
                }],
            )
            item = (
                db.query(AiProposalItem)
                .filter(AiProposalItem.question_id == 1)
                .order_by(AiProposalItem.id.desc()).first()
            )
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7,
                decision="accept_edited", edited_after={"answer": "B"},
            )
            self.assertTrue(outcome.ok)
            question = db.get(Question, 1)
            self.assertEqual(question.answer, "F=ma")
            self.assertEqual(question.options, ["E=mc^2", "F=ma"])

    def test_unrepresentable_answer_is_rejected_with_zero_write(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._prepare(db, qtype="single", options=["E=mc^2", "F=ma"], answer="E=mc^2")
            question = db.get(Question, 1)
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="q136-bad",
                items=[{
                    "idempotency_key": "q136-bad-item", "question_id": 1,
                    "kind": "answer_fix",
                    "citations": [{"chunk_id": 101, "excerpt": "牛顿第二定律 F=ma。"}],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"answer": "Z"},
                    },
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            codes = {e["code"] for e in batch["results"][0]["errors"]}
            self.assertIn("AFTER_FORMAL_CONTRACT_VIOLATION", codes)
            self.assertEqual(db.query(AiProposalItem).count(), 0)
            self.assertEqual(db.get(Question, 1).answer, "E=mc^2")

    def _letter_text_question(self, db) -> None:
        question = db.get(Question, 1)
        question.type = "single"
        question.content = "英文字母表的首字母是什么？"
        question.options = ["B", "C", "A"]
        question.answer = "A"
        question.explanation = None
        db.commit()

    def test_letter_text_options_normalization_is_idempotent(self) -> None:
        """Q139：选项正文本身是字母时，正式答案不得再被当成位置键。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            self._letter_text_question(db)
            question = db.get(Question, 1)
            self.assertEqual(
                ai_audit.formalize_after(question, {"answer": "A"}),
                {"answer": "A"},
            )
            once = ai_audit.formal_choice_payload(question, {"answer": "A"})
            self.assertEqual(once, {"answer": "A"})
            # 再规范化一次仍不变（修复前 A→B→C）。
            self.assertEqual(ai_audit.formal_choice_payload(question, once), once)
            self.assertEqual(
                ai_audit.formal_choice_payload(question, {"answer": "B"}),
                {"answer": "B"},
            )

    def test_noop_answer_accept_writes_the_same_answer(self) -> None:
        """Q139：与现状相同的答案接受后必须仍是 A，不能被写成 C。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._letter_text_question(db)
            item = self._submit(db, run_id, {"answer": "A"}, kind="format_fix", citations=[])
            self.assertEqual(item.after_payload, {"answer": "A"})
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(outcome.ok)
            question = db.get(Question, 1)
            self.assertEqual(question.answer, "A")
            self.assertTrue(is_correct_answer("A", question.answer, "single"))

    def test_accept_edited_noop_keeps_the_same_answer(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._letter_text_question(db)
            item = self._submit(db, run_id, {"tags": ["力学"]}, kind="format_fix",
                                citations=[])
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7,
                decision="accept_edited", edited_after={"answer": "A"},
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(db.get(Question, 1).answer, "A")

    def test_batch_accept_noop_keeps_the_same_answer(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._letter_text_question(db)
            item = self._submit(db, run_id, {"answer": "A"}, kind="format_fix", citations=[])
            result = ai_review.batch_decide(
                db, run_id=run_id, item_ids=[int(item.id)],
                admin_user_id=7, decision="accept",
            )
            self.assertEqual(result["accepted_count"], 1, result)
            self.assertEqual(db.get(Question, 1).answer, "A")

    def test_letter_text_real_change_without_citation_is_rejected(self) -> None:
        """真正改答案（A→B 正文）仍必须带引用，且零写入。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._letter_text_question(db)
            question = db.get(Question, 1)
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=TOKEN, idempotency_key="q139-bad",
                items=[{
                    "idempotency_key": "q139-bad-item", "question_id": 1,
                    "kind": "answer_fix", "citations": [],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"answer": "B"},
                    },
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            codes = {e["code"] for e in batch["results"][0]["errors"]}
            self.assertIn("CITATION_REQUIRED_FOR_EVIDENCE", codes)
            self.assertEqual(db.query(AiProposalItem).count(), 0)
            self.assertEqual(db.get(Question, 1).answer, "A")

    def test_dict_options_keep_original_keys_when_mapping_answer(self) -> None:
        """Q136/Q139：dict 键不是 A 起始/不连续时，答案按**原键**映射。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            question = db.get(Question, 1)
            question.type = "single"
            question.content = "牛顿第二定律的公式是哪一个？"
            question.options = {"B": "F=ma", "D": "E=mc^2"}
            question.answer = "F=ma"
            question.explanation = None
            db.commit()
            question = db.get(Question, 1)
            self.assertEqual(
                ai_audit.formal_choice_payload(
                    question,
                    {"options": {"B": "F=ma", "D": "E=mc^2"}, "answer": "D"},
                ),
                {"options": ["F=ma", "E=mc^2"], "answer": "E=mc^2"},
            )
            outcome = self._submit_and_accept(
                db, run_id,
                {"options": {"B": "F=ma", "D": "E=mc^2"}, "answer": "D"},
            )
            self.assertTrue(outcome.ok)
            question = db.get(Question, 1)
            self.assertEqual(question.options, ["F=ma", "E=mc^2"])
            self.assertEqual(question.answer, "E=mc^2")
            self.assertTrue(
                is_correct_answer("E=mc^2", question.answer, "single")
            )

    def _multiple_letter_question(self, db) -> None:
        question = db.get(Question, 1)
        question.type = "multiple"
        question.content = "以下哪些是英文字母？"
        question.options = ["B", "C", "D", "A"]
        question.answer = '["A", "B"]'
        question.explanation = None
        db.commit()

    def test_multiple_letter_text_options_are_idempotent(self) -> None:
        """Q141：多选 JSON 数组里的正文不得再被当成字母键。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            self._multiple_letter_question(db)
            question = db.get(Question, 1)
            payload = {"answer": '["A", "B"]'}
            for _ in range(4):
                payload = ai_audit.formal_choice_payload(question, payload)
                self.assertEqual(payload, {"answer": '["A", "B"]'})

    def test_multiple_noop_accept_keeps_the_same_answer(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._multiple_letter_question(db)
            item = self._submit(
                db, run_id, {"answer": '["A", "B"]'}, kind="format_fix",
                citations=[],
            )
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(outcome.ok)
            question = db.get(Question, 1)
            self.assertEqual(question.answer, '["A", "B"]')
            self.assertTrue(
                is_correct_answer(["A", "B"], question.answer, "multiple")
            )

    def test_multiple_accept_edited_noop_keeps_the_same_answer(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._multiple_letter_question(db)
            item = self._submit(db, run_id, {"tags": ["字母"]}, kind="format_fix",
                                citations=[])
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7,
                decision="accept_edited",
                edited_after={"answer": '["A", "B"]'},
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(db.get(Question, 1).answer, '["A", "B"]')

    def test_multiple_accept_edited_real_change_needs_citation(self) -> None:
        """Q141：编辑后接受若真的改了答案集合，无引用必须拒绝且零写入。"""

        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._multiple_letter_question(db)
            item = self._submit(db, run_id, {"tags": ["字母"]}, kind="format_fix",
                                citations=[])
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=7,
                    decision="accept_edited",
                    edited_after={"answer": '["D", "A"]'},
                )
            self.assertEqual(ctx.exception.code, "CITATION_REQUIRED_FOR_EVIDENCE")
            self.assertEqual(db.get(Question, 1).answer, '["A", "B"]')

    def test_multiple_batch_accept_noop_keeps_the_same_answer(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            run_id = run_id_of(db)
            self._multiple_letter_question(db)
            item = self._submit(
                db, run_id, {"answer": '["A", "B"]'}, kind="format_fix",
                citations=[],
            )
            result = ai_review.batch_decide(
                db, run_id=run_id, item_ids=[int(item.id)],
                admin_user_id=7, decision="accept",
            )
            self.assertEqual(result["accepted_count"], 1, result)
            self.assertEqual(db.get(Question, 1).answer, '["A", "B"]')

    def test_multiple_letters_input_still_converts(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            self._multiple_letter_question(db)
            question = db.get(Question, 1)
            question.options = ["F=ma", "E=mc^2", "W=Fs"]
            db.commit()
            question = db.get(Question, 1)
            self.assertEqual(
                ai_audit.formal_choice_payload(question, {"answer": "AC"}),
                {"answer": '["F=ma", "W=Fs"]'},
            )

    def test_multiple_dict_noncontiguous_keys(self) -> None:
        with sqlite_session() as db:
            seed_ready(db, questions=1)
            self._multiple_letter_question(db)
            question = db.get(Question, 1)
            question.options = {"B": "甲", "D": "乙"}
            db.commit()
            question = db.get(Question, 1)
            self.assertEqual(
                ai_audit.formal_choice_payload(
                    question,
                    {"options": {"B": "甲", "D": "乙"}, "answer": "BD"},
                ),
                {"options": ["甲", "乙"], "answer": '["甲", "乙"]'},
            )
