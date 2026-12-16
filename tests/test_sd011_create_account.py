"""SD-011: Admin > Users > Add an account. Choosing Role "Student" left User type on "Parent or guardian", so the account was refused
("Choose a user type that fits the role.") and everything typed was lost. Now a role with only one fitting type uses it, and any
refused form comes back with what was typed (never the password)."""
import html

FORM = {"act": "create", "name": "New Kid", "username": "newkid", "password": "Kid-Pass-2026x", "email": "newkid@example.com",
        "description": "Year 8 student", "phone": "+447700900123", "must_change": "1"}


def create(c, **over):
    data = dict(FORM, **over); data["csrf"] = c.csrf("/admin/users")
    return c.post("/admin/users", data, follow=False)


def test_a_student_is_created_whatever_the_type_list_was_left_on(portal):
    admin = portal.client("admin")
    create(admin, role="student", user_type="guardian")                          # the list's default when the role was changed to Student
    row = portal.one("SELECT role, user_type FROM users WHERE username = 'newkid'")
    assert row is not None, "refused"
    assert (row["role"], row["user_type"]) == ("student", "student")


def test_a_type_that_doesnt_fit_is_still_refused_and_the_form_keeps_what_was_typed(portal):
    admin = portal.client("admin")
    r = create(admin, role="parent", user_type="student", username="newparent", name="New Parent", email="newparent@example.com", description="Aunt")
    assert r.status_code in (302, 303)
    assert portal.one("SELECT 1 FROM users WHERE username = 'newparent'") is None    # a parent can't be made a student type
    page = admin.text(admin.get("/admin/users"))
    assert "Choose a user type that fits the role." in page
    for v in ("New Parent", "newparent", "newparent@example.com", "Aunt", "+447700900123"):
        assert f'value="{v}"' in page, v
    assert "Kid-Pass-2026x" not in page                                          # never the password
    again = admin.text(admin.get("/admin/users"))                                # shown once, then the form is empty again
    assert 'value="New Parent"' not in again


def test_every_other_refusal_keeps_what_was_typed(portal):
    admin = portal.client("admin")
    sid = portal.ids["parent"]
    n = portal.one("SELECT COUNT(*) FROM users")[0]
    create(admin, role="student", user_type="student", username="student", link_parent=[str(sid)])      # a username that's taken
    assert portal.one("SELECT COUNT(*) FROM users")[0] == n
    page = html.unescape(admin.text(admin.get("/admin/users")))
    assert "That username is already taken." in page
    assert 'value="New Kid"' in page and 'value="newkid@example.com"' in page and 'value="Year 8 student"' in page
    assert f'name="link_parent" value="{sid}" checked' in page
    assert "Kid-Pass-2026x" not in page
