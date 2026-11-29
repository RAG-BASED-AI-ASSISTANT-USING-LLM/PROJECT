import io
import pytest
from httpx import AsyncClient

from app.core.security import create_access_token, hash_password
from app.db.models.student_profile import StudentProfile
from app.db.models.user import User
from app.db.session import async_session_factory


async def create_test_user(username: str, email: str, role: str = "student"):
    """Helper creating a test user entity with arbitrary role."""
    async with async_session_factory() as session:
        user = User(
            username=username,
            email=email,
            password_hash=hash_password("SecurePassword123!"),
            role=role,
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()

        profile = StudentProfile(
            user_id=user.id,
            branch="CSE",
            active_semester="S7",
        )
        session.add(profile)
        await session.commit()
        await session.refresh(user)

        token = create_access_token(
            {"sub": str(user.id), "username": user.username, "role": user.role}
        )
        return user, token


# ==============================================================================
# 1. AUTHORIZATION & ACCESS CONTROL TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_admin_routes_require_authentication(async_client: AsyncClient):
    """Verify unauthorized requests to admin endpoints are rejected with 401."""
    res = await async_client.get("/api/v1/admin/subjects")
    assert res.status_code == 401

    res = await async_client.post("/api/v1/admin/subjects", json={"code": "CS701", "name": "Compiler"})
    assert res.status_code == 401

    res = await async_client.get("/api/v1/admin/documents")
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_student_cannot_access_admin_api(async_client: AsyncClient):
    """Verify student role is rejected with 403 Forbidden on all admin endpoints."""
    _, student_token = await create_test_user("student_user", "student@ktu.edu.in", role="student")
    headers = {"Authorization": f"Bearer {student_token}"}

    # Subject access
    res = await async_client.get("/api/v1/admin/subjects", headers=headers)
    assert res.status_code == 403

    res = await async_client.post(
        "/api/v1/admin/subjects",
        json={"branch": "CSE", "semester": "S7", "code": "CS701", "name": "Compiler Design"},
        headers=headers,
    )
    assert res.status_code == 403

    # Document access
    res = await async_client.get("/api/v1/admin/documents", headers=headers)
    assert res.status_code == 403

    # Document upload
    pdf_bytes = b"%PDF-1.4 dummy valid pdf content"
    files = {"file": ("notes.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    data = {
        "subject_id": "00000000-0000-0000-0000-000000000000",
        "title": "Module 1 Notes",
        "document_type": "notes",
    }
    res = await async_client.post("/api/v1/admin/documents/upload", headers=headers, files=files, data=data)
    assert res.status_code == 403


# ==============================================================================
# 2. SUBJECT MANAGEMENT TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_admin_can_create_and_list_subject(async_client: AsyncClient):
    """Verify administrator can successfully create and retrieve KTU subjects."""
    _, admin_token = await create_test_user("admin_user", "admin@ktu.edu.in", role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    payload = {
        "branch": "CSE",
        "semester": "S7",
        "code": "CST401",
        "name": "Artificial Intelligence",
        "description": "Foundational search algorithms, heuristic methods, and knowledge representation.",
    }
    res = await async_client.post("/api/v1/admin/subjects", json=payload, headers=headers)
    assert res.status_code == 201
    created = res.json()
    assert created["code"] == "CST401"
    assert created["branch"] == "CSE"
    assert created["semester"] == "S7"
    assert created["document_count"] == 0
    subject_id = created["id"]

    # List subjects
    list_res = await async_client.get("/api/v1/admin/subjects?semester=S7", headers=headers)
    assert list_res.status_code == 200
    data = list_res.json()
    assert data["total"] >= 1
    found = [s for s in data["items"] if s["id"] == subject_id]
    assert len(found) == 1
    assert found[0]["code"] == "CST401"


@pytest.mark.asyncio
async def test_admin_cannot_create_duplicate_subject_code(async_client: AsyncClient):
    """Verify duplicate subject codes are rejected with 409 Conflict."""
    _, admin_token = await create_test_user("admin_sub_dup", "admin_dup@ktu.edu.in", role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    payload = {
        "branch": "CSE",
        "semester": "S7",
        "code": "CS702",
        "name": "Machine Learning",
    }
    res1 = await async_client.post("/api/v1/admin/subjects", json=payload, headers=headers)
    assert res1.status_code == 201

    res2 = await async_client.post("/api/v1/admin/subjects", json=payload, headers=headers)
    assert res2.status_code == 409


@pytest.mark.asyncio
async def test_admin_can_update_and_delete_subject(async_client: AsyncClient):
    """Verify admin can modify subject details and safely delete a subject."""
    _, admin_token = await create_test_user("admin_update", "admin_update@ktu.edu.in", role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Create subject
    create_res = await async_client.post(
        "/api/v1/admin/subjects",
        json={"branch": "CSE", "semester": "S7", "code": "CS703", "name": "Old Name"},
        headers=headers,
    )
    subject_id = create_res.json()["id"]

    # Update subject
    patch_res = await async_client.patch(
        f"/api/v1/admin/subjects/{subject_id}",
        json={"name": "Cloud Computing", "description": "Updated description"},
        headers=headers,
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["name"] == "Cloud Computing"

    # Delete subject
    del_res = await async_client.delete(f"/api/v1/admin/subjects/{subject_id}", headers=headers)
    assert del_res.status_code == 200

    # Ensure not found
    get_res = await async_client.get(f"/api/v1/admin/subjects/{subject_id}", headers=headers)
    assert get_res.status_code == 404


# ==============================================================================
# 3. DOCUMENT UPLOAD & MANAGEMENT TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_admin_can_upload_pdf_document(async_client: AsyncClient):
    """Verify admin can upload a valid PDF document with metadata and versions."""
    _, admin_token = await create_test_user("admin_doc_uploader", "doc_uploader@ktu.edu.in", role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    # 1. Create a subject
    sub_res = await async_client.post(
        "/api/v1/admin/subjects",
        json={"branch": "CSE", "semester": "S7", "code": "CS704", "name": "Compiler Design"},
        headers=headers,
    )
    subject_id = sub_res.json()["id"]

    # 2. Upload valid PDF
    pdf_content = b"%PDF-1.5 %Valid KTU lecture notes mock binary content"
    files = {"file": ("cs704_module1.pdf", io.BytesIO(pdf_content), "application/pdf")}
    data = {
        "subject_id": subject_id,
        "title": "Compiler Design Module 1 Notes",
        "document_type": "notes",
    }
    upload_res = await async_client.post(
        "/api/v1/admin/documents/upload",
        headers=headers,
        files=files,
        data=data,
    )
    assert upload_res.status_code == 201
    doc_data = upload_res.json()
    assert doc_data["title"] == "Compiler Design Module 1 Notes"
    assert doc_data["document_type"] == "notes"
    assert doc_data["file_name"] == "cs704_module1.pdf"
    assert doc_data["subject_code"] == "CS704"
    assert "versions" in doc_data
    assert len(doc_data["versions"]) == 1
    assert doc_data["versions"][0]["version_number"] == 1
    doc_id = doc_data["id"]

    # 3. Get document details
    get_res = await async_client.get(f"/api/v1/admin/documents/{doc_id}", headers=headers)
    assert get_res.status_code == 200
    assert get_res.json()["id"] == doc_id

    # 4. Delete document
    del_res = await async_client.delete(f"/api/v1/admin/documents/{doc_id}", headers=headers)
    assert del_res.status_code == 200

    # Ensure removed
    verify_del = await async_client.get(f"/api/v1/admin/documents/{doc_id}", headers=headers)
    assert verify_del.status_code == 404


@pytest.mark.asyncio
async def test_upload_rejects_non_pdf_and_spoofed_files(async_client: AsyncClient):
    """Verify security validation rejects non-PDF extensions and invalid magic bytes."""
    _, admin_token = await create_test_user("admin_sec", "admin_sec@ktu.edu.in", role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    sub_res = await async_client.post(
        "/api/v1/admin/subjects",
        json={"branch": "CSE", "semester": "S7", "code": "CS705", "name": "Security Test"},
        headers=headers,
    )
    subject_id = sub_res.json()["id"]

    # 1. Non-PDF extension (.exe or .txt)
    files = {"file": ("malware.exe", io.BytesIO(b"MZ\x90\x00"), "application/octet-stream")}
    data = {"subject_id": subject_id, "title": "Malware", "document_type": "notes"}
    res = await async_client.post("/api/v1/admin/documents/upload", headers=headers, files=files, data=data)
    assert res.status_code == 400
    assert "Only PDF documents are allowed" in res.json()["error"]["message"]

    # 2. PDF extension but forged content (missing %PDF- header)
    files = {"file": ("fake.pdf", io.BytesIO(b"This is just plain text masquerading as a PDF"), "application/pdf")}
    res = await async_client.post("/api/v1/admin/documents/upload", headers=headers, files=files, data=data)
    assert res.status_code == 400
    assert "Missing '%PDF-' header signature" in res.json()["error"]["message"]

    # 3. Invalid document type
    pdf_content = b"%PDF-1.4 Valid Header"
    files = {"file": ("notes.pdf", io.BytesIO(pdf_content), "application/pdf")}
    invalid_type_data = {"subject_id": subject_id, "title": "Notes", "document_type": "invalid_category"}
    res = await async_client.post("/api/v1/admin/documents/upload", headers=headers, files=files, data=invalid_type_data)
    assert res.status_code == 400


@pytest.mark.asyncio
async def test_admin_dashboard_stats(async_client: AsyncClient):
    """Verify admin stats endpoint aggregates subjects, documents, and document types."""
    _, admin_token = await create_test_user("admin_metrics", "metrics@ktu.edu.in", role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Retrieve stats
    res = await async_client.get("/api/v1/admin/stats", headers=headers)
    assert res.status_code == 200
    stats = res.json()
    assert "total_subjects" in stats
    assert "total_documents" in stats
    assert "by_type" in stats


@pytest.mark.asyncio
async def test_admin_document_processing_status_separation(async_client: AsyncClient):
    """Verify list_admin_documents cleanly separates processing_status from readiness_status, preventing polling loops."""
    import uuid
    from datetime import datetime, timezone
    from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus

    _, admin_token = await create_test_user("admin_proc_sep", "proc_sep@ktu.edu.in", role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    # 1. Create a test subject
    sub_res = await async_client.post(
        "/api/v1/admin/subjects",
        json={"branch": "CSE", "semester": "S7", "code": "CS799", "name": "Separation Test"},
        headers=headers,
    )
    assert sub_res.status_code == 201
    subject_id = sub_res.json()["id"]

    # 2. Upload a valid PDF document
    pdf_content = b"%PDF-1.4 Mock PDF for polling separation test"
    files = {"file": ("test_separation.pdf", io.BytesIO(pdf_content), "application/pdf")}
    data = {
        "subject_id": subject_id,
        "title": "Separation Test Notes",
        "document_type": "notes",
    }
    upload_res = await async_client.post(
        "/api/v1/admin/documents/upload",
        headers=headers,
        files=files,
        data=data,
    )
    assert upload_res.status_code == 201
    doc_id = upload_res.json()["id"]

    # 3. Query document list - uploaded doc must have processing_status == 'UPLOADED', NOT 'PROCESSING'
    list_res = await async_client.get(f"/api/v1/admin/documents?subject_id={subject_id}", headers=headers)
    assert list_res.status_code == 200
    items = list_res.json()["items"]
    assert len(items) == 1
    doc_item = items[0]
    assert doc_item["id"] == doc_id
    assert doc_item["processing_status"] == "UPLOADED"
    assert doc_item["readiness_status"] == "EMPTY"

    # 4. Check polling status endpoint
    poll_res = await async_client.get(f"/api/v1/admin/documents/{doc_id}/processing-status", headers=headers)
    assert poll_res.status_code == 200
    assert poll_res.json()["status"] == "UPLOADED"

    # 5. Simulate an active processing job
    async with async_session_factory() as session:
        job = DocumentProcessingJob(
            document_id=uuid.UUID(doc_id),
            status=ProcessingStatus.PROCESSING.value,
            processing_started_at=datetime.now(timezone.utc),
        )
        session.add(job)
        await session.commit()

    # 6. Query document list again - now processing_status must reflect 'PROCESSING'
    list_res2 = await async_client.get(f"/api/v1/admin/documents?subject_id={subject_id}", headers=headers)
    assert list_res2.status_code == 200
    doc_item2 = list_res2.json()["items"][0]
    assert doc_item2["processing_status"] == "PROCESSING"
    assert doc_item2["readiness_status"] == "PROCESSING"

