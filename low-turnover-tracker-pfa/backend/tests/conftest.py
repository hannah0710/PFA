import asyncio
from pathlib import Path

import openpyxl
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel import SQLModel


@pytest.fixture
def mini_xlsx(tmp_path: Path) -> Path:
    """A 3-SKU workbook matching 产品库存信息.xlsx: sheet 'Sheet2', headers on
    row 1, data rows 2-4, columns 1..10 (col 2 = SKU, col 10 = 原产地).
    Images are not embedded here — image extraction is covered by a live-file test."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet2"
    ws.append([None, "SKU", "PIC", "US STOCK", "US Landing Cost", "US Stock Value",
               "CHINA STOCK", "China FoB Cost", "China Stock Value", "原产地"])
    ws.append([1, "48261", None, 2238, None, None, 0, None, None, "越南"])
    ws.append([2, "ZY-NEON-REG", None, 23508, None, None, 0, None, None, "美国"])
    ws.append([3, 50001, None, 12687, None, None, 7200, None, None, "中国"])
    path = tmp_path / "mini.xlsx"
    wb.save(path)
    return path


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite://", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    maker = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as s:
        yield s
    await engine.dispose()
