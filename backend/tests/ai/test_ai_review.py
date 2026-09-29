"""P5 管理员审核与正式引用（AC-AI-29～33）——SQLite 车道钉边界与形状。

真库车道的事务语义（409 冲突、批量 SAVEPOINT 部分失败）由
`test_ai_review_live.py` 在 PostgreSQL 上复验。
"""

from __future__ import annotations

import unittest

from app.models.ai_audit import AiAuditRun, AiProposalCitation, AiProposalItem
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

    def test_legacy_citation_without_hash_skips_content_check(self) -> None:
        """041 旧行（chunk_content_hash 为 NULL）跳过正文比对，不阻断审核。"""

        with sqlite_session() as db:
            _, item = self._prepare(db)
            citation = db.query(AiProposalCitation).one()
            citation.chunk_content_hash = None
            db.commit()
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=7, decision="accept"
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(outcome.citations_copied, 1)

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


if __name__ == "__main__":
    unittest.main()
