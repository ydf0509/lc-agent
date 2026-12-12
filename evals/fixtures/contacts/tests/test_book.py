import pytest

from contacts import AddressBook


def test_add_normalizes_phone():
    book = AddressBook()
    assert book.add_contact("张三", "+86 138 0013 8000").phone == "138-0013-8000"


def test_add_rejects_invalid():
    with pytest.raises(ValueError):
        AddressBook().add_contact("李四", "12345")
