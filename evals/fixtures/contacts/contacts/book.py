import csv
import io
import re
from dataclasses import dataclass


@dataclass
class Contact:
    name: str
    phone: str
    email: str = ""


class AddressBook:
    def __init__(self) -> None:
        self._contacts: dict[str, Contact] = {}

    def add_contact(self, name: str, phone: str, email: str = "") -> Contact:
        if name in self._contacts:
            raise ValueError(f"contact {name!r} already exists")
        digits = re.sub(r"\D", "", phone)
        if digits.startswith("0086"):
            digits = digits[4:]
        elif digits.startswith("86") and len(digits) == 13:
            digits = digits[2:]
        if len(digits) != 11 or not digits.startswith("1"):
            raise ValueError(f"invalid mobile number: {phone!r}")
        normalized = f"{digits[:3]}-{digits[3:7]}-{digits[7:]}"
        contact = Contact(name=name, phone=normalized, email=email.strip().lower())
        self._contacts[name] = contact
        return contact

    def update_contact(self, name: str, phone: str | None = None, email: str | None = None) -> Contact:
        contact = self._contacts[name]
        if phone is not None:
            digits = re.sub(r"\D", "", phone)
            if digits.startswith("0086"):
                digits = digits[4:]
            elif digits.startswith("86") and len(digits) == 13:
                digits = digits[2:]
            if len(digits) != 11 or not digits.startswith("1"):
                raise ValueError(f"invalid mobile number: {phone!r}")
            contact.phone = f"{digits[:3]}-{digits[3:7]}-{digits[7:]}"
        if email is not None:
            contact.email = email.strip().lower()
        return contact

    def import_csv(self, text: str) -> list[str]:
        """导入 name,phone,email 格式的 CSV，返回导入失败的行描述。"""
        errors = []
        for row in csv.DictReader(io.StringIO(text)):
            name = (row.get("name") or "").strip()
            phone = row.get("phone") or ""
            digits = re.sub(r"\D", "", phone)
            if digits.startswith("0086"):
                digits = digits[4:]
            elif digits.startswith("86") and len(digits) == 13:
                digits = digits[2:]
            if len(digits) != 11 or not digits.startswith("1"):
                errors.append(f"{name}: invalid mobile number {phone!r}")
                continue
            normalized = f"{digits[:3]}-{digits[3:7]}-{digits[7:]}"
            if name in self._contacts:
                self._contacts[name].phone = normalized
            else:
                self._contacts[name] = Contact(name=name, phone=normalized, email=(row.get("email") or "").strip().lower())
        return errors

    def find_by_phone(self, phone: str) -> Contact | None:
        for contact in self._contacts.values():
            if contact.phone == phone:
                return contact
        return None
