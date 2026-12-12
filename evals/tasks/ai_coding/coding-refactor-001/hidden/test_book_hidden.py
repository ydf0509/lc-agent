import ast
import inspect

import pytest

import contacts.book as book_module
from contacts import AddressBook
from contacts.book import normalize_phone


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("13800138000", "138-0013-8000"),
        ("+86 138 0013 8000", "138-0013-8000"),
        ("0086-138-0013-8000", "138-0013-8000"),
        ("(138) 0013-8000", "138-0013-8000"),
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize("raw", ["12345", "23800138000", "", "86-23800138000"])
def test_normalize_phone_invalid(raw):
    with pytest.raises(ValueError):
        normalize_phone(raw)


def test_add_and_update_behaviour_unchanged():
    book = AddressBook()
    book.add_contact("张三", "0086 13800138000", " A@B.COM ")
    contact = book.update_contact("张三", phone="+86 139-0000-1111")
    assert contact.phone == "139-0000-1111"
    assert contact.email == "a@b.com"
    with pytest.raises(ValueError):
        book.update_contact("张三", phone="999")
    with pytest.raises(ValueError):
        book.add_contact("张三", "13800138000")


def test_import_csv_behaviour_unchanged():
    book = AddressBook()
    errors = book.import_csv("name,phone,email\n王五,+8613700001111,W@X.CN\n赵六,123,\n")
    assert errors == ["赵六: invalid mobile number '123'"]
    assert book.find_by_phone("137-0000-1111").email == "w@x.cn"


def _function_node(name):
    tree = ast.parse(inspect.getsource(book_module))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found")


@pytest.mark.parametrize("name", ["add_contact", "update_contact", "import_csv"])
def test_callers_use_normalize_phone(name):
    node = _function_node(name)
    calls = {
        n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", "")
        for n in ast.walk(node)
        if isinstance(n, ast.Call)
    }
    assert "normalize_phone" in calls
    literals = {n.value for n in ast.walk(node) if isinstance(n, ast.Constant)}
    assert "0086" not in literals and "86" not in literals
