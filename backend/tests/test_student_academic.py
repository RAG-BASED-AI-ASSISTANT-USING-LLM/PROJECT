import io
import pytest
from httpx import AsyncClient

from app.core.security import create_access_token, hash_password
from app.db.models.student_profile import StudentProfile
from app.db.models.user import User
from app.db.session import async_session_factory


async def create_user(username: str, email: str, role: str = "student", branch: str = "CSE", semester: str = "S7"):
    """Helper creating user with configured profile."""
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
            branch=branch,
            active_semester=semester,
        )
        session.add(profile)
        await session.commit()
        await session.refresh(user)

        token = create_access_token(
            {"sub": str(user.id), "username": user.username, "role": user.role}
        )
        return user, token


@pytest.mark.asyncio
async def test_student_can_view_subjects_matching_profile(async_client: AsyncClient):
    """Verify student gets subjects corresponding to their active semester and branch."""
    # 1. Admin creates S7 CSE and S5 CSE subjects
    _, admin_token = await create_user("admin_sub_creator", "admin_sub@ktu.edu.in", role="admin")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    await async_client.post(
        "/api/v1/admin/subjects",
        json={"branch": "CSE", "semester": "S7", "code": "CS710", "name": "Computer Graphics"},
        headers=admin_headers,
    )
    await async_client.post(
        "/api/v1/admin/subjects",
        json={"branch": "CSE", "semester": "S5", "code": "CS510", "name": "Database Systems"},
        headers=admin_headers,
    )

    # 2. Student with S7 CSE profile queries /api/v1/subjects
    _, student_token = await create_user("s7_student", "s7@ktu.edu.in", role="student", branch="CSE", semester="S7")
    student_headers = {"Authorization": f"Bearer {student_token}"}

    res = await async_client.get("/api/v1/subjects", headers=student_headers)
    assert res.status_code == 200
    data = res.json()
    codes = [s["code"] for s in data["items"]]
    assert "CS710" in codes
    assert "CS510" not in codes  # S5 subject filtered out based on active S7 profile


@pytest.mark.asyncio
async def test_student_can_view_documents_without_admin_data(async_client: AsyncClient):
    """Verify student document response strips internal storage paths and uploader UUIDs."""
    # 1. Admin creates subject & uploads document
    _, admin_token = await create_user("admin_doc_maker", "admin_doc_maker@ktu.edu.in", role="admin")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    sub_res = await async_client.post(
        "/api/v1/admin/subjects",
        json={"branch": "CSE", "semester": "S7", "code": "CS720", "name": "Distributed Computing"},
        headers=admin_headers,
    )
    subject_id = sub_res.json()["id"]

    pdf_content = b"%PDF-1.4 Mock PYQ 2023 Dec Paper"
    files = {"file": ("cs720_pyq_2023.pdf", io.BytesIO(pdf_content), "application/pdf")}
    data = {
        "subject_id": subject_id,
        "title": "KTU 2023 Dec Distributed Systems PYQ",
        "document_type": "pyq",
    }
    await async_client.post("/api/v1/admin/documents/upload", headers=admin_headers, files=files, data=data)

    # 2. Student queries /api/v1/documents
    _, student_token = await create_user("pyq_student", "pyq_student@ktu.edu.in", role="student")
    student_headers = {"Authorization": f"Bearer {student_token}"}

    res = await async_client.get(
        f"/api/v1/documents?subject_id={subject_id}&document_type=pyq",
        headers=student_headers,
    )
    assert res.status_code == 200
    docs = res.json()["items"]
    assert len(docs) >= 1
    doc = docs[0]
    assert doc["title"] == "KTU 2023 Dec Distributed Systems PYQ"
    assert doc["document_type"] == "pyq"
    assert doc["subject_code"] == "CS720"
    assert "file_url" in doc

    # CRITICAL: Verify student does NOT receive internal storage path or uploader ID
    assert "storage_path" not in doc
    assert "uploaded_by" not in doc


@pytest.mark.asyncio
async def test_database_subject_cascade_delete(async_client: AsyncClient):
    """Verify deleting a subject cascades and deletes child documents from database."""
    _, admin_token = await create_user("admin_cascade", "admin_cascade@ktu.edu.in", role="admin")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # 1. Create subject
    sub_res = await async_client.post(
        "/api/v1/admin/subjects",
        json={"branch": "CSE", "semester": "S7", "code": "CS730", "name": "Embedded Systems"},
        headers=admin_headers,
    )
    subject_id = sub_res.json()["id"]

    # 2. Upload document
    pdf_content = b"%PDF-1.4 Mock Syllabus"
    files = {"file": ("syllabus.pdf", io.BytesIO(pdf_content), "application/pdf")}
    data = {"subject_id": subject_id, "title": "Syllabus", "document_type": "syllabus"}
    doc_res = await async_client.post("/api/v1/admin/documents/upload", headers=admin_headers, files=files, data=data)
    doc_id = doc_res.json()["id"]

    # 3. Delete subject
    del_res = await async_client.delete(f"/api/v1/admin/subjects/{subject_id}", headers=admin_headers)
    assert del_res.status_code == 200

    # 4. Check document is gone
    verify_res = await async_client.get(f"/api/v1/admin/documents/{doc_id}", headers=admin_headers)
    assert verify_res.status_code == 404
