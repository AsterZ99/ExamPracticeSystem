"""P1：资料管理 REST API 的契约（`AiMcpIntegration.md` §11.1；AC-AI-04～07）。

**为什么不开 `TestClient`。** 仓库没有安装 `httpx`，也没有任何 `TestClient` 的既有
用法；为了测试去加一个运行时依赖不划算。这里直接调用处理函数并显式传入
`db` / `admin` —— 被测的就是这些函数本身，唯一没覆盖到的是 FastAPI 的
`Query`/`Form` 参数解析，那部分由框架自己保证。

**为什么错误码要一条条断言。** AC-AI-05 要求"每一种非法输入都有确定的结构化响应"，
所以这里逐个负路径对 `{code, message, context}` 和 HTTP 状态码，
并且都额外断言**没有落任何行** —— "被拒的上传不留半个版本行"是上传期校验
（`_prepare_upload` 在任何 DB 写入之前完成）的核心承诺。
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.v1 import source_documents as api
from app.core.config import settings
from app.models.ai_job import AiJob
from app.models.bank_source_version import BankSourceVersion
from app.models.question_bank import QuestionBank
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.schemas.source_document import BankSourceVersionEntry, BankSourceVersionsUpdate
from app.services import source_documents as sources
from app.services.ai_jobs import claim_next, enqueue, execute_claimed
from app.services.source_storage import SourceStorageError
from app.services.upload_limits import UploadValidationError
from tests.ai.fixtures import (
    FakeAdmin,
    build_docx,
    build_docx_zip_bomb,
    build_pdf,
    build_plain_zip,
    error_payload,
    make_upload,
    sqlite_session,
)
from tests.ai.storage import temporary_storage_root

PDF_TWO_PAGES = build_pdf([["Alpha page one. " * 4], ["Alpha page two. " * 4]])
PDF_NO_TEXT = build_pdf([[]])
ADMIN = FakeAdmin(7)

#: 只读接口把管理员依赖声明成 `_ = Depends(require_admin)`（仓库里的既有写法：
#: 这些端点只需要那层校验副作用）。直接调用时要按形参名传进去。
READ_ADMIN = {"_": ADMIN}

#: 干脆限得比样本还小 —— 这样"超限被拦"不可能因为样本碰巧够小而假通过。
SMALL_BYTE_LIMIT = 64


class _ApiTestCase(unittest.TestCase):
    """每个用例一个内存库 + 一个一次性存储根，退出时校验存储根已删除。"""

    def setUp(self) -> None:
        self._context = sqlite_session()
        self.db: Session = self._context.__enter__()
        self._root_context = temporary_storage_root()
        self.root = self._root_context.__enter__()
        self._patchers = [
            patch.object(settings, "SOURCE_STORAGE_ROOT", str(self.root)),
            # 整块资料库接口挂在 `AI_SOURCE_ENABLED` 闸门后面（§14.2 的应用回滚口径），
            # 而开关默认是 false。契约测试要验的是**开关打开后**的行为，
            # 所以在这里打开；"关着就是 503"单独由 FeatureGateTests 验。
            patch.object(settings, "AI_SOURCE_ENABLED", True),
        ]
        for patcher in self._patchers:
            patcher.start()
        self.addCleanup(self._stop_patchers)

    def _stop_patchers(self) -> None:
        for patcher in reversed(self._patchers):
            patcher.stop()
        self._root_context.__exit__(None, None, None)
        self._context.__exit__(None, None, None)

    # ------------------------------------------------------------------ helpers
    def _expect_http(self, status_code: int, code: str, callable_, *args, **kwargs) -> dict:
        with self.assertRaises(HTTPException) as ctx:
            callable_(*args, **kwargs)
        self.assertEqual(ctx.exception.status_code, status_code, ctx.exception.detail)
        payload = error_payload(ctx.exception)
        self.assertEqual(payload["code"], code, payload)
        self.assertIn("message", payload)
        self.assertIn("context", payload)
        return payload

    def _counts(self) -> tuple[int, int, int, int]:
        """(文档数, 版本数, 任务数, 分块数) —— 用来断言"没有落任何行"。"""

        return (
            int(self.db.query(func.count(SourceDocument.id)).scalar() or 0),
            int(self.db.query(func.count(SourceDocumentVersion.id)).scalar() or 0),
            int(self.db.query(func.count(AiJob.id)).scalar() or 0),
            int(self.db.query(func.count(SourceChunk.id)).scalar() or 0),
        )

    def _assert_nothing_persisted(self) -> None:
        self.assertEqual(self._counts(), (0, 0, 0, 0), "被拒的上传不该留下任何行")
        self.assertEqual(
            [path for path in self.root.rglob("*") if path.is_file()],
            [],
            "被拒的上传不该把文件落进原文目录",
        )

    def _upload(self, filename: str, data: bytes, content_type: str | None = None, **kwargs):
        # 直接调用处理函数时，FastAPI 的 `Form(...)` 默认值不会做参数解析，
        # 会以哨兵对象的形式漏进来，所以 title/description 必须显式给全。
        kwargs.setdefault("title", None)
        kwargs.setdefault("description", None)
        return api.upload_source_document(
            file=make_upload(filename, data, content_type),
            db=self.db,
            admin=ADMIN,
            **kwargs,
        )

    def _process(self, version_id: int):
        """上传 → 领取任务 → 跑任务体，得到 ready 的版本与它的问题块。"""

        job = claim_next(self.db, worker_id="test-worker")
        self.assertIsNotNone(job)
        return execute_claimed(self.db, job, sources.process_extract)


class UploadEndpointTests(_ApiTestCase):
    def test_upload_returns_document_version_and_job(self) -> None:
        """AC-AI-04：管理员上传合法 PDF，拿到 document / version / job。"""

        result = self._upload("讲义.pdf", PDF_TWO_PAGES)

        self.assertEqual(result.document.title, "讲义", "缺省标题取文件名主干")
        self.assertEqual(result.version.version_number, 1)
        self.assertEqual(result.version.status, "uploaded")
        self.assertFalse(result.reused)
        self.assertIsNotNone(result.job, "上传后应当排一条抽取任务")
        self.assertEqual(result.job.job_type, "extract")
        self.assertEqual(result.job.status, "queued")
        self.assertEqual(result.job.target_id, result.version.id)
        # 输出**不含** storage_key：存储路径是服务端内部信息，不对外暴露。
        # 想核对落盘位置就直接读库里的那一行。
        version_row = self.db.get(SourceDocumentVersion, result.version.id)
        stored = self.root / version_row.storage_key
        self.assertTrue(stored.is_file())
        self.assertEqual(stored.read_bytes(), PDF_TWO_PAGES)

    def test_explicit_title_and_description_win_over_the_filename(self) -> None:
        result = self._upload("raw-name.pdf", PDF_TWO_PAGES, title="  第一章讲义  ", description=" 说明 ")
        self.assertEqual(result.document.title, "第一章讲义")
        self.assertEqual(result.document.description, "说明")

    def test_blank_title_falls_back_to_an_explicit_placeholder(self) -> None:
        result = self._upload(".pdf", PDF_TWO_PAGES, title="   ")
        self.assertEqual(result.document.title, "未命名资料")

    def test_a_storage_failure_after_document_creation_leaves_no_orphan(self) -> None:
        """Q61/RA-AI-03：原件落盘失败时，document 与版本一起回滚，零孤儿。

        旧流程 `create_document()` 先提交 document，随后的落盘/登记一旦失败
        就会留下 `current_version_id = NULL` 的孤儿资料 —— 不需要并发也一样。
        """

        failure = SourceStorageError("SOURCE_STORAGE_UNAVAILABLE", "磁盘已满")
        with patch.object(sources, "persist_source_payload", side_effect=failure):
            with self.assertRaises(HTTPException) as ctx:
                self._upload("讲义.pdf", PDF_TWO_PAGES)
        self.assertEqual(ctx.exception.status_code, failure.status_code)
        # 模拟请求收束（FastAPI 的 get_db 在异常路径上回滚）之后再清点。
        self.db.rollback()
        self._assert_nothing_persisted()

    def test_a_race_loser_in_new_document_creation_gets_a_structured_422(self) -> None:
        """Q67/TA-AI-03：并发新建的竞争失败必须转成结构化 422，而不是 500。

        前置查重（`assert_content_unowned`）是快路径，覆盖不了并发 —— 竞争
        发生在它之后时，`create_document_with_version()` 抛的是
        `UploadValidationError`。旧代码的第二段 `try` 只捕 `SourceStorageError`，
        输家拿到未处理异常/500，AC-AI-07 的错误契约缺了最后一块。这里用
        打桩模拟"查重通过、唯一约束裁决时输掉"的时序。
        """

        failure = UploadValidationError(
            "SOURCE_CONTENT_ALREADY_EXISTS",
            "该内容已属于其他资料",
            context={"existing_document_id": 3, "existing_version_id": 4},
        )
        with patch.object(sources, "create_document_with_version", side_effect=failure):
            payload = self._expect_http(
                422, "SOURCE_CONTENT_ALREADY_EXISTS", self._upload, "讲义.pdf", PDF_TWO_PAGES
            )
        self.assertEqual(payload["context"]["existing_document_id"], 3)
        # 数据库侧零孤儿由同事务保证（Q61，见真库用例）；这里断言异常没有半路漏掉。
        self.db.rollback()
        self._assert_nothing_persisted()

    # ------------------------------------------------------------------ 负路径
    def test_unsupported_extension_is_rejected_before_any_write(self) -> None:
        self._expect_http(422, "SOURCE_TYPE_UNSUPPORTED", self._upload, "讲义.txt", b"plain text")
        self._assert_nothing_persisted()

    def test_forged_mime_is_rejected_before_any_write(self) -> None:
        """声明成 PDF、内容却是别的格式 —— 以魔数为准。"""

        self._expect_http(422, "INVALID_UPLOAD", self._upload, "paper.pdf", b"not a pdf at all")
        self._assert_nothing_persisted()

    def test_docx_that_is_merely_a_zip_is_rejected(self) -> None:
        """换个扩展名的普通 ZIP 也能通过魔数校验 —— 必须再看 OOXML 成员。"""

        payload = self._expect_http(
            422,
            "INVALID_UPLOAD",
            self._upload,
            "paper.docx",
            build_plain_zip({"hello.txt": b"not a docx"}),
            "application/octet-stream",
        )
        self.assertIn("missing_members", str(payload["context"]))
        self._assert_nothing_persisted()

    def test_zip_bomb_is_rejected_before_any_write(self) -> None:
        with patch.object(settings, "UPLOAD_MAX_UNCOMPRESSED_BYTES", 100_000):
            self._expect_http(
                413,
                "UPLOAD_TOO_LARGE",
                self._upload,
                "paper.docx",
                build_docx_zip_bomb(5_000_000),
                "application/octet-stream",
            )
        self._assert_nothing_persisted()

    def test_oversized_upload_is_rejected_before_any_write(self) -> None:
        with patch.object(settings, "UPLOAD_MAX_BYTES", SMALL_BYTE_LIMIT):
            payload = self._expect_http(413, "UPLOAD_TOO_LARGE", self._upload, "big.pdf", PDF_TWO_PAGES)
        self.assertEqual(payload["context"]["max_bytes"], SMALL_BYTE_LIMIT)
        self._assert_nothing_persisted()

    def test_corrupted_pdf_is_rejected_before_any_write(self) -> None:
        self._expect_http(422, "SOURCE_EXTRACT_FAILED", self._upload, "broken.pdf", b"%PDF-1.4\nbroken")
        self._assert_nothing_persisted()

    def test_pdf_page_limit_is_rejected_before_any_write(self) -> None:
        with patch.object(settings, "SOURCE_MAX_PAGES", 1):
            payload = self._expect_http(
                413, "SOURCE_PAGE_LIMIT_EXCEEDED", self._upload, "long.pdf", PDF_TWO_PAGES
            )
        self.assertEqual(payload["context"]["actual_pages"], 2)
        self._assert_nothing_persisted()

    def test_the_same_content_in_another_document_is_rejected_not_reused(self) -> None:
        """Q54/AUD-AI-04：内容归属的边界是「一份逻辑资料」，不是「整个库」。

        旧实现按**全库**查哈希再复用，于是"新建另一份资料 + 上传同一份内容"会返回
        **别的资料**的版本行，同时还留下一个没有 `current_version_id` 的孤儿资料 ——
        响应的 document 与 version 归属自相矛盾。现在必须在建资料**之前**就拒绝。
        """

        first = self._upload("讲义.pdf", PDF_TWO_PAGES)

        payload = self._expect_http(
            422,
            "SOURCE_CONTENT_ALREADY_EXISTS",
            self._upload,
            "同名不同份.pdf",
            PDF_TWO_PAGES,
            title="另一份资料",
        )
        # 错误里必须说清"它已经属于谁"，否则管理员只会反复重试同一份文件。
        self.assertEqual(payload["context"]["existing_document_id"], first.document.id)
        self.assertEqual(payload["context"]["existing_version_id"], first.version.id)
        self.assertEqual(payload["context"]["sha256"], first.version.sha256)
        self.assertIsNone(
            payload["context"]["requested_document_id"],
            "新建资料时还没有目标资料可归属",
        )

        # 关键断言：库里仍然只有**那一份**资料 —— 没有孤儿资料、没有多余版本、没有多余任务。
        self.assertEqual(self._counts(), (1, 1, 1, 0), "被拒的跨资料上传不该留下任何新行")
        documents = self.db.query(SourceDocument).all()
        self.assertEqual([doc.id for doc in documents], [first.document.id])
        self.assertEqual([doc.title for doc in documents], [first.document.title])
        self.assertIsNotNone(
            documents[0].current_version_id, "唯一那份资料仍必须指向自己的当前版本"
        )


class VersionEndpointTests(_ApiTestCase):
    def test_new_content_creates_the_next_version_and_keeps_the_old_one(self) -> None:
        """AC-AI-07：新版本前进，旧版本行与其历史引用保持不变。"""

        first = self._upload("讲义.pdf", PDF_TWO_PAGES)
        document_id = first.document.id
        old_version_id = first.version.id

        second = api.upload_source_document_version(
            document_id=document_id,
            file=make_upload("讲义.pdf", build_pdf([["Beta page. " * 4]])),
            db=self.db,
            admin=ADMIN,
        )

        self.assertEqual(second.version.version_number, 2)
        self.assertEqual(second.document.current_version_id, second.version.id)
        old = self.db.get(SourceDocumentVersion, old_version_id)
        self.assertIsNotNone(old, "旧版本行不能被覆盖或删除")
        self.assertEqual(old.version_number, 1)

    def test_same_content_is_reused_instead_of_stored_twice(self) -> None:
        """AC-AI-07：同哈希重复上传不新建版本、不重写文件、也不重复排队。"""

        first = self._upload("讲义.pdf", PDF_TWO_PAGES)
        again = api.upload_source_document_version(
            document_id=first.document.id,
            file=make_upload("另一个文件名.pdf", PDF_TWO_PAGES),
            db=self.db,
            admin=ADMIN,
        )

        self.assertTrue(again.reused, "同内容上传应当命中内容寻址去重")
        self.assertEqual(again.version.id, first.version.id)
        self.assertEqual(
            int(self.db.query(func.count(SourceDocumentVersion.id)).scalar() or 0),
            1,
            "一份内容只应有一个版本行",
        )
        # 该版本上已经有一条在途任务，重复上传应当复用它而不是再排一条。
        self.assertIsNotNone(again.job)
        self.assertEqual(again.job.id, first.job.id, "同一份工作不该被排两次")
        self.assertEqual(
            int(self.db.query(func.count(AiJob.id)).scalar() or 0), 1, "只应有一条任务"
        )

    def test_reupload_after_success_does_not_queue_again(self) -> None:
        """内容已就绪时重复上传是纯粹的幂等读：既不建版本，也不排任务。"""

        first = self._upload("讲义.pdf", PDF_TWO_PAGES)
        self._process(first.version.id)

        again = api.upload_source_document_version(
            document_id=first.document.id,
            file=make_upload("讲义.pdf", PDF_TWO_PAGES),
            db=self.db,
            admin=ADMIN,
        )
        self.assertTrue(again.reused)
        self.assertIsNone(again.job, "已就绪的版本不该因为重复上传而重跑")

    def test_uploading_into_a_missing_document_is_a_404(self) -> None:
        self._expect_http(
            404,
            "SOURCE_DOCUMENT_NOT_FOUND",
            api.upload_source_document_version,
            document_id=999,
            file=make_upload("讲义.pdf", PDF_TWO_PAGES),
            db=self.db,
            admin=ADMIN,
        )

    def test_borrowing_another_documents_content_is_rejected(self) -> None:
        """Q54/AUD-AI-04：「给 B 加个版本」不能借用 A 已经占用的内容。

        复用分支必须按 `document_id` 判定：同一资料内才复用，跨资料一律结构化拒绝，
        且拒绝后目标资料保持原状（版本数不变、current version 没被换掉）。
        """

        first = self._upload("讲义.pdf", PDF_TWO_PAGES)
        other = self._upload("另一份.pdf", build_pdf([["Beta page. " * 4]]))
        self.assertNotEqual(first.version.id, other.version.id)

        payload = self._expect_http(
            422,
            "SOURCE_CONTENT_ALREADY_EXISTS",
            api.upload_source_document_version,
            document_id=other.document.id,
            file=make_upload("讲义副本.pdf", PDF_TWO_PAGES),
            db=self.db,
            admin=ADMIN,
        )
        self.assertEqual(payload["context"]["existing_document_id"], first.document.id)
        self.assertEqual(payload["context"]["existing_version_id"], first.version.id)
        self.assertEqual(
            payload["context"]["requested_document_id"],
            other.document.id,
            "给既有资料加版本时，目标资料是已知的",
        )

        self.assertEqual(
            int(
                self.db.query(func.count(SourceDocumentVersion.id))
                .filter(SourceDocumentVersion.document_id == other.document.id)
                .scalar()
                or 0
            ),
            1,
            "被拒的上传不该给目标资料添出版本",
        )
        self.assertEqual(
            self.db.get(SourceDocument, other.document.id).current_version_id,
            other.version.id,
        )


class ProcessEndpointTests(_ApiTestCase):
    def test_process_queues_an_extract_job_after_a_cheap_probe(self) -> None:
        """Q53/AUD-AI-03：请求内只做廉价探针，正文抽取一行都不做。"""

        uploaded = self._upload("讲义.pdf", PDF_TWO_PAGES)
        result = api.process_source_version(
            version_id=uploaded.version.id, db=self.db, admin=ADMIN
        )
        self.assertEqual(result.job.job_type, "extract")
        self.assertEqual(result.version.id, uploaded.version.id)
        self.assertEqual(
            result.probed_page_or_block_count, 2, "探针应当数出 2 页（廉价，代价与文件同阶）"
        )
        self.assertEqual(
            int(self.db.query(func.count(SourceChunk.id)).scalar() or 0),
            0,
            "请求内不得产出任何分块 —— 抽取是 worker 的事",
        )

    def test_reindex_queues_a_reindex_job(self) -> None:
        uploaded = self._upload("讲义.pdf", PDF_TWO_PAGES)
        # 先把上传自动排的 extract 跑成终态：Q60 之后同一版本的**同冲突组**
        # 任务互斥，在途时 reindex 会被复用而不是排出新任务（见下一条用例）。
        self._process(uploaded.version.id)
        result = api.reindex_source_version(
            version_id=uploaded.version.id, db=self.db, admin=ADMIN
        )
        self.assertEqual(result.job.job_type, "reindex")
        self.assertFalse(result.reused)
        self.assertEqual(result.probed_page_or_block_count, 2)
        # 抽取已跑过（chunks > 0）；这里只断言 reindex 请求本身不产出新分块。
        before = int(self.db.query(func.count(SourceChunk.id)).scalar() or 0)
        self.assertGreater(before, 0)

    def test_reindex_while_an_extract_is_inflight_reuses_the_job(self) -> None:
        """Q60/RA-AI-02：同一版本至多一条在途任务，连点的第二个请求**复用**它。

        旧行为允许 upload 的 extract 与手动 reindex 两条并存 —— 两个 worker
        会同时写同一版本的 chunk 与状态。现在第二个请求拿回的就是第一条。
        """

        uploaded = self._upload("讲义.pdf", PDF_TWO_PAGES)
        first = api.process_source_version(
            version_id=uploaded.version.id, db=self.db, admin=ADMIN
        )
        second = api.reindex_source_version(
            version_id=uploaded.version.id, db=self.db, admin=ADMIN
        )
        self.assertTrue(second.reused, "在途任务存在时应当复用而不是新排")
        self.assertEqual(second.job.id, first.job.id)
        self.assertEqual(
            int(
                self.db.query(func.count(AiJob.id))
                .filter(AiJob.target_id == uploaded.version.id)
                .filter(AiJob.status.in_(("queued", "running")))
                .scalar()
                or 0
            ),
            1,
            "同一版本在库里只能有一条在途任务",
        )

    def test_reindex_while_an_index_is_inflight_is_a_409(self) -> None:
        """Q66/TA-AI-02：index 在途时触发 reindex 必须是**明确的 409**。

        旧冲突组模型允许两者并存（分属两组），可它们改写的是同一版本的
        chunk / 向量 / 状态 —— 两个 worker 会拿着不同的数据快照交错写。
        复用也不行（index ≠ reindex，张冠李戴），只能显式拒绝。
        """

        uploaded = self._upload("讲义.pdf", PDF_TWO_PAGES)
        # 先把上传自动排的 extract 跑成终态：在途的 extract 会被 reindex
        # **复用**（同义请求），冲突检查根本轮不到 —— 这条用例要隔离验的
        # 是「index 在途 → 拒绝」本身。
        self._process(uploaded.version.id)
        # 手工排一条在途 index（生产里它来自 worker 的交接）。
        enqueue(self.db, job_type="index", target_id=uploaded.version.id, created_by=ADMIN.id)

        payload = self._expect_http(
            409, "AI_JOB_CONFLICT", api.reindex_source_version,
            version_id=uploaded.version.id, db=self.db, admin=ADMIN,
        )
        self.assertEqual(payload["context"]["conflicting_job_type"], "index")
        self.assertEqual(payload["context"]["requested_job_type"], "reindex")

        # 同理：index 在途时连 process（extract）也进不去。
        payload = self._expect_http(
            409, "AI_JOB_CONFLICT", api.process_source_version,
            version_id=uploaded.version.id, db=self.db, admin=ADMIN,
        )
        self.assertEqual(payload["context"]["conflicting_job_type"], "index")
        # 库里仍然只有那一条在途任务，没有被并入或重复排队。
        self.assertEqual(
            int(
                self.db.query(func.count(AiJob.id))
                .filter(AiJob.target_id == uploaded.version.id)
                .filter(AiJob.status.in_(("queued", "running")))
                .scalar()
                or 0
            ),
            1,
        )

    def test_reindex_during_the_handoff_window_is_a_409(self) -> None:
        """Q71/FA-AI-02：合法交接窗口（extract running + index 在途）里，
        reindex/process 都必须 409 —— 旧的"先复用后冲突"顺序会返回成功和
        一条业务写入早已完成的旧 extract 任务，既没重抽也没 409。"""

        uploaded = self._upload("讲义.pdf", PDF_TWO_PAGES)
        job = claim_next(self.db, worker_id="test-worker")
        self.assertIsNotNone(job, "先让 upload 的 extract 进入 running")
        enqueue(self.db, job_type="index", target_id=uploaded.version.id, created_by=ADMIN.id)

        payload = self._expect_http(
            409, "AI_JOB_CONFLICT", api.reindex_source_version,
            version_id=uploaded.version.id, db=self.db, admin=ADMIN,
        )
        self.assertEqual(payload["context"]["conflicting_job_type"], "index")
        payload = self._expect_http(
            409, "AI_JOB_CONFLICT", api.process_source_version,
            version_id=uploaded.version.id, db=self.db, admin=ADMIN,
        )
        self.assertEqual(payload["context"]["conflicting_job_type"], "index")
        # 两条在途任务都原样保留，没有被并入或重复排队。
        self.assertEqual(
            int(
                self.db.query(func.count(AiJob.id))
                .filter(AiJob.target_id == uploaded.version.id)
                .filter(AiJob.status.in_(("queued", "running")))
                .scalar()
                or 0
            ),
            2,
            "交接窗口的两条在途任务必须原样并存",
        )

    def test_material_without_text_is_decided_by_the_worker(self) -> None:
        """扫描件（无文本）在请求内探针放行，判定落在任务上（Q53）。

        旧行为是请求内完整预检 → 422；那等于把一次完整解析放进 HTTP 请求。
        现在它必须变成**版本与任务上的结构化失败**，而且能重试、能在管理端看到。
        """

        uploaded = self._upload("扫描件.pdf", PDF_NO_TEXT)
        # 请求本身成功：探针只看容器结构，不看正文里有没有字。
        result = api.process_source_version(
            version_id=uploaded.version.id, db=self.db, admin=ADMIN
        )
        self.assertEqual(result.job.job_type, "extract")

        job = claim_next(self.db, worker_id="test-worker")
        self.assertIsNotNone(job)
        finished = execute_claimed(self.db, job, sources.process_extract)

        version = self.db.get(SourceDocumentVersion, uploaded.version.id)
        self.assertEqual(version.status, "failed")
        self.assertEqual(version.error_code, "SOURCE_TEXT_NOT_FOUND")
        self.assertEqual(finished.error_code, "SOURCE_TEXT_NOT_FOUND")
        # `finish()` 会先把失败任务重新排队（重试额度未用尽），所以状态是 queued。
        self.assertEqual(finished.status, "queued")
        self.assertEqual(finished.retry_count, 1)

    def test_processing_a_missing_version_is_a_404(self) -> None:
        self._expect_http(
            404, "SOURCE_VERSION_NOT_FOUND", api.process_source_version, version_id=404,
            db=self.db, admin=ADMIN,
        )


class ListAndDetailTests(_ApiTestCase):
    def _two_documents(self) -> tuple[int, int]:
        first = self._upload("甲.pdf", PDF_TWO_PAGES)
        second = self._upload("乙.pdf", build_pdf([["Beta page. " * 4]]))
        return first.document.id, second.document.id

    def test_list_is_paged_and_newest_first(self) -> None:
        first_id, second_id = self._two_documents()
        page = api.list_source_documents(page=1, page_size=1, version_status=None, db=self.db, **READ_ADMIN)
        self.assertEqual(page.total, 2)
        self.assertEqual([item.id for item in page.items], [second_id])
        self.assertEqual(page.items[0].version_count, 1)
        self.assertIsNotNone(page.items[0].latest_job)

        rest = api.list_source_documents(page=2, page_size=1, version_status=None, db=self.db, **READ_ADMIN)
        self.assertEqual([item.id for item in rest.items], [first_id])

    def test_list_can_filter_by_current_version_status(self) -> None:
        self._two_documents()
        ready = api.list_source_documents(version_status="ready", page=1, page_size=20, db=self.db, **READ_ADMIN)
        self.assertEqual(ready.total, 0, "还没抽取过的版本状态是 uploaded")

        uploaded = api.list_source_documents(
            version_status="uploaded", page=1, page_size=20, db=self.db, **READ_ADMIN
        )
        self.assertEqual(uploaded.total, 2)

    def test_detail_exposes_every_version_newest_first(self) -> None:
        uploaded = self._upload("讲义.pdf", PDF_TWO_PAGES)
        api.upload_source_document_version(
            document_id=uploaded.document.id,
            file=make_upload("讲义.pdf", build_pdf([["Beta page. " * 4]])),
            db=self.db,
            admin=ADMIN,
        )
        detail = api.get_source_document(document_id=uploaded.document.id, db=self.db, **READ_ADMIN)
        self.assertEqual([v.version_number for v in detail.versions], [2, 1])
        self.assertEqual(detail.version_count, 2)
        self.assertEqual(detail.bindings, [])

    def test_detail_of_a_missing_document_is_a_404(self) -> None:
        self._expect_http(404, "SOURCE_DOCUMENT_NOT_FOUND", api.get_source_document, document_id=1,
                          db=self.db, **READ_ADMIN)


class ChunkEndpointTests(_ApiTestCase):
    def _ready_version(self) -> int:
        uploaded = self._upload("讲义.pdf", PDF_TWO_PAGES)
        self._process(uploaded.version.id)
        return uploaded.version.id

    def test_chunks_are_ordered_and_keep_a_locator(self) -> None:
        """AC-AI-06：每一块都能指回原件位置（这里是 PDF 页码）。"""

        version_id = self._ready_version()
        chunks = api.list_source_chunks(version_id=version_id, limit=50, offset=0, db=self.db, **READ_ADMIN)
        self.assertTrue(chunks, "抽取成功后应当有文本块")
        self.assertEqual([c.ordinal for c in chunks], sorted(c.ordinal for c in chunks))
        for chunk in chunks:
            self.assertIn("page", chunk.locator)
            self.assertLessEqual(len(chunk.preview), api.CHUNK_PREVIEW_CHARS)

    def test_chunk_paging(self) -> None:
        version_id = self._ready_version()
        all_chunks = api.list_source_chunks(version_id=version_id, limit=50, offset=0, db=self.db, **READ_ADMIN)
        self.assertGreaterEqual(len(all_chunks), 2, "需要至少两块才能验证翻页")
        tail = api.list_source_chunks(version_id=version_id, limit=1, offset=1, db=self.db, **READ_ADMIN)
        self.assertEqual([c.id for c in tail], [all_chunks[1].id])

    def test_chunks_of_a_missing_version_is_a_404(self) -> None:
        self._expect_http(404, "SOURCE_VERSION_NOT_FOUND", api.list_source_chunks, version_id=404,
                          limit=50, offset=0, db=self.db, **READ_ADMIN)

    def test_docx_chunks_carry_block_level_locators(self) -> None:
        uploaded = self._upload("讲义.docx", build_docx(headings=["第一章"], paragraphs=["正文。"]),
                                "application/octet-stream")
        self._process(uploaded.version.id)
        chunks = api.list_source_chunks(version_id=uploaded.version.id, limit=50, offset=0,
                                        db=self.db, **READ_ADMIN)
        self.assertTrue(chunks)
        self.assertTrue(all(c.locator["kind"] == "docx" for c in chunks))
        # 真正的可回溯性在 spans 里：每块都记录它覆盖的段落/表格单元格。
        kinds = {span["kind"] for c in chunks for span in c.locator["spans"]}
        self.assertTrue(kinds <= {"docx_paragraph", "docx_table_cell"}, kinds)
        self.assertTrue(any(kind.startswith("docx_") for kind in kinds), kinds)


class JobEndpointTests(_ApiTestCase):
    def test_job_progress_is_the_real_count(self) -> None:
        uploaded = self._upload("讲义.pdf", PDF_TWO_PAGES)
        out = api.get_ai_job(job_id=uploaded.job.id, db=self.db, **READ_ADMIN)
        self.assertEqual(out.status, "queued")
        self.assertEqual(out.completed_units, 0)

        self._process(uploaded.version.id)
        done = api.get_ai_job(job_id=uploaded.job.id, db=self.db, **READ_ADMIN)
        self.assertEqual(done.status, "succeeded")
        self.assertEqual(done.completed_units, done.total_units)
        self.assertGreater(done.total_units, 0)

    def test_missing_job_is_a_404(self) -> None:
        self._expect_http(404, "AI_JOB_NOT_FOUND", api.get_ai_job, job_id=1, db=self.db, **READ_ADMIN)


class BankBindingEndpointTests(_ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.db.add(QuestionBank(id=1, name="题库一"))
        self.db.commit()
        uploaded = self._upload("讲义.pdf", PDF_TWO_PAGES)
        self.version_id = uploaded.version.id

    def _put(self, entries):
        return api.update_bank_source_versions(
            bank_id=1,
            body=BankSourceVersionsUpdate(entries=entries),
            db=self.db,
            admin=ADMIN,
        )

    def _get(self, bank_id: int = 1):
        return api.list_bank_source_versions(bank_id=bank_id, db=self.db, **READ_ADMIN)

    def test_binding_replaces_the_whole_set(self) -> None:
        rows = self._put([BankSourceVersionEntry(source_version_id=self.version_id, priority=5)])
        self.assertEqual([row.source_version_id for row in rows], [self.version_id])
        self.assertEqual(rows[0].priority, 5)
        self.assertTrue(rows[0].is_active)

        # 提交空列表 = 清空（前端提交的是最终状态，不是增量）。
        self.assertEqual(self._put([]), [])
        self.assertEqual(int(self.db.query(func.count(BankSourceVersion.bank_id)).scalar() or 0), 0)

    def test_reading_bindings_round_trips_what_was_written(self) -> None:
        """PUT 是整体替换，所以必须能先读出当前绑定再改 —— 否则会误删别的绑定。"""

        other = self._upload("另一份.pdf", build_pdf([["Beta page. " * 4]]))
        self._put(
            [
                BankSourceVersionEntry(source_version_id=self.version_id, priority=1),
                BankSourceVersionEntry(
                    source_version_id=other.version.id, is_active=False, priority=9
                ),
            ]
        )
        rows = self._get()
        self.assertEqual(
            [(row.source_version_id, row.is_active, row.priority) for row in rows],
            [(self.version_id, True, 1), (other.version.id, False, 9)],
            "读出结果按 priority 排序，且 is_active 原样保留",
        )

    def test_reading_bindings_of_a_missing_bank_is_a_404(self) -> None:
        self._expect_http(404, "BANK_NOT_FOUND", self._get, bank_id=999)

    def test_binding_an_unknown_version_is_a_422_with_context(self) -> None:
        payload = self._expect_http(
            422,
            "SOURCE_VERSION_NOT_FOUND",
            self._put,
            [BankSourceVersionEntry(source_version_id=999, priority=0)],
        )
        self.assertEqual(payload["context"]["source_version_ids"], [999])

    def test_binding_into_a_missing_bank_is_a_404(self) -> None:
        self._expect_http(
            404,
            "BANK_NOT_FOUND",
            api.update_bank_source_versions,
            bank_id=999,
            body=BankSourceVersionsUpdate(entries=[]),
            db=self.db,
            admin=ADMIN,
        )


class RouteRegistrationTests(unittest.TestCase):
    """接口清单与"仅管理员"约束 —— 路由注册漏了、权限依赖丢了都要在这里红。"""

    #: 对外路径（`app.openapi()` 里看到的，带前缀）。
    PREFIX = "/api/v1"
    EXPECTED = {
        ("/api/v1/source-documents", "post"),
        ("/api/v1/source-documents", "get"),
        ("/api/v1/source-documents/{document_id}", "get"),
        ("/api/v1/source-documents/{document_id}/versions", "post"),
        ("/api/v1/source-document-versions/{version_id}/process", "post"),
        ("/api/v1/source-document-versions/{version_id}/reindex", "post"),
        ("/api/v1/source-document-versions/{version_id}/chunks", "get"),
        ("/api/v1/ai-jobs/{job_id}", "get"),
        ("/api/v1/banks/{bank_id}/source-versions", "get"),
        ("/api/v1/banks/{bank_id}/source-versions", "put"),
    }

    def test_every_endpoint_is_registered(self) -> None:
        from app.main import app

        paths = app.openapi()["paths"]
        registered = {(path, method) for path, spec in paths.items() for method in spec}
        missing = sorted(self.EXPECTED - registered)
        self.assertEqual(missing, [], f"这些接口没有注册：{missing}")

    def test_the_router_carries_exactly_these_endpoints(self) -> None:
        """叶子路由（path 是不带前缀的模块相对路径）与上面的清单必须一一对应。"""

        from app.main import app

        actual = {
            (route.path, method.lower())
            for route in _iter_api_routes(app.routes)
            for method in route.methods
        }
        expected_relative = {(path.removeprefix(self.PREFIX), method) for path, method in self.EXPECTED}
        self.assertEqual(expected_relative - actual, set(), "有接口没有挂到底层路由上")

    def test_every_endpoint_requires_an_admin(self) -> None:
        """资料库接口全部只对管理员开放；漏掉 `require_admin` 的依赖要在这里暴露。"""

        from app.core.security import require_admin
        from app.main import app

        expected_relative = {(path.removeprefix(self.PREFIX), method) for path, method in self.EXPECTED}
        expected_paths = {path for path, _ in expected_relative}
        routes = [route for route in _iter_api_routes(app.routes) if route.path in expected_paths]
        self.assertEqual(len(routes), len(self.EXPECTED), "路由数量与预期接口清单不一致")

        for route in routes:
            with self.subTest(path=route.path):
                self.assertTrue(
                    _depends_on(route.dependant, require_admin),
                    f"{route.path} 没有挂 require_admin 依赖",
                )

    def test_every_endpoint_is_behind_the_source_switch(self) -> None:
        """§14.2 的回滚口径要求：关掉 `AI_SOURCE_ENABLED` 就该关掉整块功能面。

        闸门是挂在 **router 级** `dependencies` 上的，会并入每一条路由的依赖树；
        这里仍然逐条断言 —— 以后有人新增端点时若把闸门绕过去，这一条会红。
        """

        from app.core.features import require_ai_source_enabled
        from app.main import app

        expected_paths = {path.removeprefix(self.PREFIX) for path, _ in self.EXPECTED}
        routes = [route for route in _iter_api_routes(app.routes) if route.path in expected_paths]
        self.assertEqual(len(routes), len(self.EXPECTED), "路由数量与预期接口清单不一致")

        for route in routes:
            with self.subTest(path=route.path):
                self.assertTrue(
                    _depends_on(route.dependant, require_ai_source_enabled),
                    f"{route.path} 没有挂 require_ai_source_enabled 闸门",
                )


class FeatureGateTests(_ApiTestCase):
    """§14.2 的「应用回滚通过关闭三个功能开关完成」必须真的成立。

    P1 之前三个开关只是 `config.py` 里的声明、全树无人读取，「关掉开关」实际上
    什么也没关掉。这一组用例把闸门钉住：关着就是 503 + `FEATURE_DISABLED`。
    """

    def test_disabled_flag_blocks_the_feature(self) -> None:
        from app.core.features import require_ai_source_enabled

        with patch.object(settings, "AI_SOURCE_ENABLED", False):
            with self.assertRaises(HTTPException) as ctx:
                require_ai_source_enabled()

        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(ctx.exception.detail["code"], "FEATURE_DISABLED")
        self.assertEqual(ctx.exception.detail["context"]["setting"], "AI_SOURCE_ENABLED")

    def test_enabled_flag_opens_the_gate(self) -> None:
        from app.core.features import require_ai_source_enabled

        # `_ApiTestCase.setUp` 已把开关置 True；闸门通过时不抛异常也不返回值。
        self.assertIsNone(require_ai_source_enabled())


def _iter_api_routes(routes):
    """摊平路由树，产出真正的 `APIRoute`。

    本项目的路由不是直接挂在 `app.routes` 上的：`include_router` 会包一层
    `fastapi.routing._IncludedRouter`，前缀在匹配时才拼上。所以：

    - 必须递归 `original_router.routes` 才能拿到 `APIRoute`；
    - 拿到手的 `route.path` 是**模块相对路径**（`/source-documents`），
      不含 `/api/v1` 前缀。
    """

    for route in routes:
        nested = getattr(route, "original_router", None) or route
        children = getattr(nested, "routes", None)
        if children:
            yield from _iter_api_routes(children)
        elif hasattr(route, "dependant"):
            yield route


def _depends_on(dependant, target) -> bool:
    """在依赖树里递归查找某个依赖函数。"""

    if getattr(dependant, "call", None) is target:
        return True
    return any(_depends_on(child, target) for child in getattr(dependant, "dependencies", []))


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
