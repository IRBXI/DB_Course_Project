from psycopg import AsyncConnection
from psycopg.rows import DictRow

type Connection = AsyncConnection[DictRow]
