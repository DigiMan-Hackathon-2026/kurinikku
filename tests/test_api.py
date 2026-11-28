from fastapi.testclient import TestClient

from kurinikku import ClinicService
from kurinikku.api import MAX_IMAGE_BYTES, create_app
from kurinikku.contracts import AdReading
from fakes import FakeMl, match, record
from test_service import FakeReader

AUTH = {"Authorization": "Bearer t"}


def client(reader=None, ml=None, token="t"):
    reader = reader or FakeReader(AdReading(clinic_name="デイビュー"))
    service = ClinicService(reader, ml or FakeMl(match(0.97), records={"C9": record("C9")}))
    return TestClient(create_app(service, token=token))


def image(data=b"img", mime="image/jpeg"):
    return {"image": ("ad.jpg", data, mime)}


def test_identify_image_returns_clinic_result():
    with client() as c:
        r = c.post("/v1/clinic/identify-image", files=image(), headers=AUTH)
    assert r.status_code == 200 and r.json()["status"] == "confirmed" and r.json()["ad_name"] == "デイビュー"


def test_identify_reading_and_select():
    with client() as c:
        r = c.post("/v1/clinic/identify-reading", json={"clinic_name": "デイビュー", "name_ko": "데이뷰"}, headers=AUTH)
        s = c.post("/v1/clinic/select", json={"candidate_id": "C9", "reading": {"clinic_name": "デイビュー"}}, headers=AUTH)
    assert r.json()["status"] == "confirmed"
    assert s.json()["status"] == "confirmed" and s.json()["clinic"]["id"] == "C9"


def test_engine_error_is_200_with_error_status():
    with client(reader=FakeReader(error=TimeoutError())) as c:
        r = c.post("/v1/clinic/identify-image", files=image(), headers=AUTH)
    assert r.status_code == 200 and r.json()["status"] == "error"


def test_wrong_or_missing_token_is_401_and_healthz_is_open():
    with client() as c:
        assert c.post("/v1/clinic/select", json={"candidate_id": "C9"}).status_code == 401
        assert c.post("/v1/clinic/select", json={"candidate_id": "C9"}, headers={"Authorization": "Bearer x"}).status_code == 401
        assert c.get("/healthz").json() == {"status": "ok"}


def test_auth_fails_closed_for_unknown_paths_and_root_path():
    with client() as c:
        assert c.get("/docs").status_code == 401 and c.get("/nope").status_code == 401
    service = ClinicService(FakeReader(), FakeMl())
    with TestClient(create_app(service, token="t"), root_path="/api") as c:
        assert c.post("/api/v1/clinic/select", json={"candidate_id": "C9"}).status_code == 401
        assert c.get("/api/healthz").status_code == 200


def test_empty_token_disables_auth():
    with client(token="") as c:
        assert c.post("/v1/clinic/select", json={"candidate_id": "C9"}).status_code == 200


def test_bad_token_is_rejected_before_the_body_is_read():
    with client() as c:
        r = c.post("/v1/clinic/identify-image", files=image(b"x" * 1000), headers={"Authorization": "Bearer x"})
    assert r.status_code == 401


def test_chunked_body_over_limit_is_413_while_streaming():
    def chunks():
        for _ in range(11):
            yield b"x" * (1024 * 1024)

    with client() as c:
        r = c.post("/v1/clinic/select", content=chunks(), headers=AUTH | {"Content-Type": "application/json"})
    assert r.status_code == 413


def test_rejects_non_image_and_oversized_upload():
    with client() as c:
        assert c.post("/v1/clinic/identify-image", files=image(mime="text/plain"), headers=AUTH).status_code == 415
        big = image(b"x" * (MAX_IMAGE_BYTES + 1))
        assert c.post("/v1/clinic/identify-image", files=big, headers=AUTH).status_code == 413


def test_unexpected_exception_still_returns_200_error_result():
    service = ClinicService(None, FakeMl(match(0.97)))
    service._decide = None  # 서비스 안에서 예상 못 한 TypeError
    with TestClient(create_app(service, token="t"), raise_server_exceptions=False) as c:
        r = c.post("/v1/clinic/identify-reading", json={"clinic_name": "x"}, headers=AUTH)
    assert r.status_code == 200 and r.json()["status"] == "error"


def test_bad_content_length_is_400_and_big_json_is_413():
    with client() as c:
        assert c.post("/v1/clinic/select", content=b"{}", headers=AUTH | {"content-length": "abc"}).status_code == 400
        big = {"clinic_name": "x", "ad_text": "a" * 70_000}
        assert c.post("/v1/clinic/identify-reading", json=big, headers=AUTH).status_code == 413


def test_null_ad_text_is_accepted_and_long_names_are_rejected():
    with client() as c:
        ok = c.post("/v1/clinic/identify-reading", json={"clinic_name": "デイビュー", "ad_text": None}, headers=AUTH)
        long = c.post("/v1/clinic/identify-reading", json={"clinic_name": "x" * 2001}, headers=AUTH)
    assert ok.json()["status"] == "confirmed" and long.status_code == 422
