from asyncio import to_thread
from secrets import token_urlsafe

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError


class Argon2PasswordHasher:
    def __init__(self) -> None:
        self.hasher = PasswordHasher()
        self.dummy_hash = self.hasher.hash(token_urlsafe(32))

    async def hash(self, password: str) -> str:
        return await to_thread(self.hasher.hash, password)

    async def verify(self, password: str, encoded: str | None) -> bool:
        try:
            return await to_thread(self.hasher.verify, encoded or self.dummy_hash, password)
        except VerificationError:
            return False
