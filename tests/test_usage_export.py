"""E1-67: most used resource per team and the CSV export of team usage."""
import csv
import io
from datetime import date

from app.models import Reservation, ReservationStatus, Resource, Role, User
from tests.conftest import auth_headers
from tests.test_approvals_usage import _setup_data, _utc

DAY = date(2026, 11, 23)
PARAMS = {"start_date": "2026-11-23", "end_date": "2026-11-23"}


def _add_reservations(db, admin):
    _, team_robotics, team_iot, managed_res, _, u_rob, u_iot = _setup_data(db, admin)
    second_res = Resource(name="Osciloscop Rigol", category_id=managed_res.category_id, admins=[admin])
    db.add(second_res)
    db.flush()
    db.add_all(
        [
            # Echipa Robotică: 1h Prusa + 3h Osciloscop -> top = Osciloscop Rigol
            Reservation(user_id=u_rob.id, resource_id=managed_res.id, team_id=team_robotics.id,
                        start_at=_utc(DAY, 8), end_at=_utc(DAY, 9), status=ReservationStatus.APPROVED),
            Reservation(user_id=u_rob.id, resource_id=second_res.id, team_id=team_robotics.id,
                        start_at=_utc(DAY, 9), end_at=_utc(DAY, 12), status=ReservationStatus.COMPLETED),
            # Echipa IoT: 1h Prusa
            Reservation(user_id=u_iot.id, resource_id=managed_res.id, team_id=team_iot.id,
                        start_at=_utc(DAY, 13), end_at=_utc(DAY, 14), status=ReservationStatus.APPROVED),
            # Fără echipă: 30 min Prusa (counted under "Fără echipă")
            Reservation(user_id=u_iot.id, resource_id=managed_res.id, team_id=None,
                        start_at=_utc(DAY, 15), end_at=_utc(DAY, 15, 30), status=ReservationStatus.APPROVED),
            # Not counted
            Reservation(user_id=u_iot.id, resource_id=second_res.id, team_id=team_iot.id,
                        start_at=_utc(DAY, 16), end_at=_utc(DAY, 18), status=ReservationStatus.PENDING),
        ]
    )
    db.commit()
    return managed_res, second_res


def _rows(response):
    text = response.content.decode("utf-8")
    assert text.startswith("﻿"), "BOM so Excel shows diacritics"
    return list(csv.reader(io.StringIO(text[1:]), delimiter=";"))


def test_usage_includes_most_used_resource_per_team(client, db, admin):
    _add_reservations(db, admin)
    response = client.get("/approvals/usage", params=PARAMS, headers=auth_headers(admin))
    assert response.status_code == 200
    by_team = {row["team_name"]: row for row in response.json()}
    assert by_team["Echipa Robotică"]["top_resource_name"] == "Osciloscop Rigol"
    assert by_team["Echipa Robotică"]["reserved_hours"] == 4.0
    assert by_team["Echipa IoT"]["top_resource_name"] == "Prusa MK4"
    assert by_team["Fără echipă"]["reserved_hours"] == 0.5


def test_usage_export_returns_csv_with_header_rows_and_total(client, db, admin):
    _add_reservations(db, admin)
    response = client.get("/approvals/usage/export", params=PARAMS, headers=auth_headers(admin))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert (
        response.headers["content-disposition"]
        == 'attachment; filename="rrm-utilizare-2026-11-23_2026-11-23.csv"'
    )
    assert _rows(response) == [
        ["Echipă", "Rezervări", "Ore rezervate", "Procent din total (%)", "Cea mai folosită resursă"],
        ["Echipa Robotică", "2", "4", "72,73", "Osciloscop Rigol"],
        ["Echipa IoT", "1", "1", "18,18", "Prusa MK4"],
        ["Fără echipă", "1", "0,5", "9,09", "Prusa MK4"],
        ["Total", "4", "5,5", "100", ""],
    ]


def test_usage_export_filters_by_resource(client, db, admin):
    managed_res, _ = _add_reservations(db, admin)
    response = client.get(
        "/approvals/usage/export",
        params={**PARAMS, "resource_id": managed_res.id},
        headers=auth_headers(admin),
    )
    rows = _rows(response)
    assert [row[0] for row in rows[1:]] == ["Echipa IoT", "Echipa Robotică", "Fără echipă", "Total"]  # 1h each: by name
    assert rows[-1] == ["Total", "3", "2,5", "100", ""]


def test_usage_export_without_data_has_only_header_and_zero_total(client, db, admin):
    response = client.get("/approvals/usage/export", params=PARAMS, headers=auth_headers(admin))
    assert response.status_code == 200
    assert _rows(response) == [
        ["Echipă", "Rezervări", "Ore rezervate", "Procent din total (%)", "Cea mai folosită resursă"],
        ["Total", "0", "0", "0", ""],
    ]


def test_usage_export_permissions_and_validation(client, db, admin, student):
    assert client.get("/approvals/usage/export").status_code == 401
    assert client.get("/approvals/usage/export", headers=auth_headers(student)).status_code == 403

    other_admin = User(email="alt.admin@student.usv.ro", first_name="Alt", last_name="Admin", role=Role.ADMIN)
    db.add(other_admin)
    db.commit()
    managed_res, _ = _add_reservations(db, admin)
    # An admin cannot export a resource they do not manage.
    response = client.get(
        "/approvals/usage/export",
        params={"resource_id": managed_res.id},
        headers=auth_headers(other_admin),
    )
    assert response.status_code == 403
    response = client.get(
        "/approvals/usage/export",
        params={"start_date": "2026-11-25", "end_date": "2026-11-23"},
        headers=auth_headers(admin),
    )
    assert response.status_code == 422
