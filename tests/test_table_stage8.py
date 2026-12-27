# tests/test_table_stage8.py
"""Этап 8: оформление в общих правилах и названия связей в поиске дубликатов."""

from tests.test_clients import _headers, world  # noqa: F401

URL = "/api/user-custom-tables"
TABLES = "/api/tables"


async def test_rule_styles_and_duplicate_names(client, world):  # noqa: F811
    h = await _headers(client, world[2], "a_admin")
    r = await client.post(
        URL,
        json={
            "name": "Дубли",
            "visibility": "shared",
            "columns": [{"name": "Кто", "data_type": "user"}, {"name": "N", "data_type": "number"}],
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    k = {c["name"]: c["key"] for c in r.json()["columns"]}
    user_id = world[1]["owner"]
    for _ in range(2):
        r = await client.post(f"{URL}/{tid}/rows", json={"values": {k["Кто"]: user_id, k["N"]: 1}}, headers=h)
        assert r.status_code == 201, r.text
    report = (await client.get(f"{URL}/{tid}/duplicates?columns={k['Кто']},{k['N']}", headers=h)).json()
    group = report["groups"][0]
    assert group["values"][k["Кто"]] == user_id and group["labels"] == {k["Кто"]: "owner"}

    url = f"{TABLES}/uct_{tid}/rules"
    base = {"id": "r1", "column": k["N"], "op": "gt", "value": 0}
    ok = await client.put(url, json={"rules": [{**base, "target": "row", "textColor": "red", "bold": True}]}, headers=h)
    assert ok.status_code == 200, ok.text
    saved = (await client.get(url, headers=h)).json()["rules"][0]
    assert (saved["target"], saved["textColor"], saved["bold"], saved["color"]) == ("row", "red", True, None)
    assert (await client.put(url, json={"rules": [base]}, headers=h)).status_code == 422
    assert (await client.put(url, json={"rules": [{**base, "textColor": "pink"}]}, headers=h)).status_code == 422
