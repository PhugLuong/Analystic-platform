# ruff: noqa: E501  (catalog table: one item per line)
"""Generate the synthetic "Vietnamese grocery chain" export files (task T36).

Everything here is invented by this script from a fixed seed: no real brand, person or business. The four files imitate
what a point-of-sale program exports (title rows, a total row, Vietnamese number format, dd/mm/yyyy dates). Running the
script twice gives identical bytes. Only the standard library and openpyxl are used.

Usage: python bench/vnstore/build_data.py --out ../data/vnstore/raw
"""
from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import io
import random
import re
import sys
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import Workbook

SEED = 20251101
FIRST_DAY = date(2024, 1, 1)
LAST_DAY = date(2025, 10, 31)
EXPORT_DAY = "01/11/2025"
BRANCHES = [("Chi nhánh Cầu Giấy", 0.40), ("Chi nhánh Hà Đông", 0.33), ("Chi nhánh Long Biên", 0.27)]
CHANNELS = [("Tại quầy", 0.70), ("Giao hàng", 0.20), ("Sàn TMĐT", 0.10)]
PROVINCES = [("Hà Nội", 72), ("Bắc Ninh", 6), ("Hưng Yên", 5), ("Hải Phòng", 4), ("Vĩnh Phúc", 4), ("Hà Nam", 3),
             ("Thái Nguyên", 3), ("Nam Định", 3)]
# Lunar New Year: busy run-up, then a few quiet days.
TET = {2024: date(2024, 2, 10), 2025: date(2025, 1, 29)}
MONTH_FACTOR = {1: 1.15, 2: 1.1, 3: 0.95, 4: 0.95, 5: 1.0, 6: 0.95, 7: 0.9, 8: 0.95, 9: 1.0, 10: 1.05, 11: 1.1, 12: 1.5}
HOUR_WEIGHT = {7: 3, 8: 5, 9: 4, 10: 3, 11: 4, 12: 4, 13: 3, 14: 2, 15: 3, 16: 4, 17: 7, 18: 8, 19: 7, 20: 4, 21: 2}

# (name, group, unit, price in VND). Generic names only.
CATALOG: list[tuple[str, str, str, int]] = [
    ("Sữa tươi tiệt trùng 1L", "Sữa và chế phẩm", "Hộp", 32000),
    ("Sữa tươi tiệt trùng ít đường 1L", "Sữa và chế phẩm", "Hộp", 33000),
    ("Sữa tươi tiệt trùng 180ml (lốc 4 hộp)", "Sữa và chế phẩm", "Lốc", 30000),
    ("Sữa tươi hương dâu 180ml (lốc 4 hộp)", "Sữa và chế phẩm", "Lốc", 31000),
    ("Sữa đặc có đường 380g", "Sữa và chế phẩm", "Lon", 24000),
    ("Sữa chua uống men sống 100ml (lốc 4 chai)", "Sữa và chế phẩm", "Lốc", 28000),
    ("Sữa chua ăn có đường (lốc 4 hộp)", "Sữa và chế phẩm", "Lốc", 26000),
    ("Sữa bột trẻ em 900g", "Sữa và chế phẩm", "Hộp", 485000),
    ("Sữa bột người lớn 400g", "Sữa và chế phẩm", "Hộp", 215000),
    ("Sữa đậu nành 1L", "Sữa và chế phẩm", "Hộp", 22000),
    ("Sữa hạt 1L", "Sữa và chế phẩm", "Hộp", 42000),
    ("Phô mai lát (hộp 10 lát)", "Sữa và chế phẩm", "Hộp", 38000),
    ("Bơ lạt 200g", "Sữa và chế phẩm", "Thanh", 52000),
    ("Váng sữa (lốc 4 hộp)", "Sữa và chế phẩm", "Lốc", 34000),
    ("Sữa pha sẵn 110ml (lốc 4 hộp)", "Sữa và chế phẩm", "Lốc", 52000),
    ("Nước suối 500ml", "Đồ uống", "Chai", 5000),
    ("Nước suối 1,5L", "Đồ uống", "Chai", 9000),
    ("Nước ngọt có ga 1,5L", "Đồ uống", "Chai", 19000),
    ("Nước ngọt có ga lon 330ml", "Đồ uống", "Lon", 10000),
    ("Trà xanh đóng chai 455ml", "Đồ uống", "Chai", 11000),
    ("Trà đào đóng chai 455ml", "Đồ uống", "Chai", 12000),
    ("Nước tăng lực lon 250ml", "Đồ uống", "Lon", 12000),
    ("Cà phê hòa tan 3 trong 1 (hộp 20 gói)", "Đồ uống", "Hộp", 58000),
    ("Cà phê sữa lon 240ml", "Đồ uống", "Lon", 14000),
    ("Nước cam ép 1L", "Đồ uống", "Hộp", 34000),
    ("Nước dừa đóng hộp 330ml", "Đồ uống", "Hộp", 15000),
    ("Bia lon 330ml", "Đồ uống", "Lon", 16000),
    ("Nước ép táo 1L", "Đồ uống", "Hộp", 36000),
    ("Trà túi lọc (hộp 25 gói)", "Đồ uống", "Hộp", 32000),
    ("Nước khoáng có ga 500ml", "Đồ uống", "Chai", 12000),
    ("Nước yến lon 190ml", "Đồ uống", "Lon", 24000),
    ("Gạo thơm túi 5kg", "Lương thực", "Túi", 98000),
    ("Gạo tẻ thường túi 10kg", "Lương thực", "Túi", 165000),
    ("Gạo nếp 1kg", "Lương thực", "Túi", 38000),
    ("Mì gói tôm chua cay", "Lương thực", "Gói", 4500),
    ("Mì gói hương vị gà", "Lương thực", "Gói", 4200),
    ("Mì gói thùng 30 gói", "Lương thực", "Thùng", 120000),
    ("Phở ăn liền", "Lương thực", "Gói", 8000),
    ("Bún khô 500g", "Lương thực", "Gói", 22000),
    ("Miến dong 200g", "Lương thực", "Gói", 35000),
    ("Bột mì đa dụng 1kg", "Lương thực", "Gói", 24000),
    ("Yến mạch 500g", "Lương thực", "Hộp", 62000),
    ("Cháo ăn liền", "Lương thực", "Gói", 7000),
    ("Mì trứng 500g", "Lương thực", "Gói", 28000),
    ("Nui xoắn 400g", "Lương thực", "Gói", 18000),
    ("Hủ tiếu khô 500g", "Lương thực", "Gói", 26000),
    ("Nước mắm 500ml", "Gia vị và dầu ăn", "Chai", 42000),
    ("Nước mắm 1L", "Gia vị và dầu ăn", "Chai", 78000),
    ("Nước tương 500ml", "Gia vị và dầu ăn", "Chai", 22000),
    ("Dầu ăn đậu nành 1L", "Gia vị và dầu ăn", "Chai", 52000),
    ("Dầu ăn đậu nành 2L", "Gia vị và dầu ăn", "Chai", 98000),
    ("Dầu ăn tinh luyện can 5L", "Gia vị và dầu ăn", "Can", 235000),
    ("Muối i-ốt 500g", "Gia vị và dầu ăn", "Gói", 6000),
    ("Đường trắng 1kg", "Gia vị và dầu ăn", "Gói", 26000),
    ("Đường phèn 500g", "Gia vị và dầu ăn", "Gói", 28000),
    ("Hạt nêm 900g", "Gia vị và dầu ăn", "Gói", 62000),
    ("Bột ngọt 454g", "Gia vị và dầu ăn", "Gói", 32000),
    ("Tiêu đen xay 50g", "Gia vị và dầu ăn", "Hũ", 18000),
    ("Tương ớt chai 250g", "Gia vị và dầu ăn", "Chai", 16000),
    ("Giấm gạo 500ml", "Gia vị và dầu ăn", "Chai", 14000),
    ("Bột canh tôm 200g", "Gia vị và dầu ăn", "Gói", 9000),
    ("Bánh quy bơ hộp 400g", "Bánh kẹo và snack", "Hộp", 56000),
    ("Bánh quy kem gói 140g", "Bánh kẹo và snack", "Gói", 18000),
    ("Bánh gạo vị ngọt gói 150g", "Bánh kẹo và snack", "Gói", 24000),
    ("Snack khoai tây gói 52g", "Bánh kẹo và snack", "Gói", 12000),
    ("Snack rong biển gói 30g", "Bánh kẹo và snack", "Gói", 14000),
    ("Kẹo dẻo trái cây gói 100g", "Bánh kẹo và snack", "Gói", 15000),
    ("Kẹo cà phê gói 150g", "Bánh kẹo và snack", "Gói", 17000),
    ("Kẹo bạc hà gói 100g", "Bánh kẹo và snack", "Gói", 12000),
    ("Sô cô la thanh 40g", "Bánh kẹo và snack", "Thanh", 21000),
    ("Hạt điều rang muối 200g", "Bánh kẹo và snack", "Hộp", 68000),
    ("Hạt hướng dương 200g", "Bánh kẹo và snack", "Gói", 22000),
    ("Mứt Tết hộp 500g", "Bánh kẹo và snack", "Hộp", 85000),
    ("Hộp bánh Tết tổng hợp 600g", "Bánh kẹo và snack", "Hộp", 135000),
    ("Bánh bông lan gói 300g", "Bánh kẹo và snack", "Gói", 32000),
    ("Kẹo lạc gói 200g", "Bánh kẹo và snack", "Gói", 25000),
    ("Trứng gà (vỉ 10 quả)", "Thực phẩm tươi", "Vỉ", 34000),
    ("Thịt ba rọi khay 500g", "Thực phẩm tươi", "Khay", 62000),
    ("Thịt bò xay khay 300g", "Thực phẩm tươi", "Khay", 78000),
    ("Ức gà phi lê khay 500g", "Thực phẩm tươi", "Khay", 52000),
    ("Cá basa phi lê 500g", "Thực phẩm tươi", "Khay", 48000),
    ("Tôm thẻ đông lạnh 500g", "Thực phẩm tươi", "Gói", 115000),
    ("Xúc xích heo (gói 5 cây)", "Thực phẩm tươi", "Gói", 38000),
    ("Giò lụa 500g", "Thực phẩm tươi", "Cây", 75000),
    ("Rau muống bó", "Thực phẩm tươi", "Bó", 8000),
    ("Cà chua khay 500g", "Thực phẩm tươi", "Khay", 22000),
    ("Khoai tây túi 1kg", "Thực phẩm tươi", "Túi", 28000),
    ("Hành tây túi 1kg", "Thực phẩm tươi", "Túi", 24000),
    ("Chuối túi 1kg", "Thực phẩm tươi", "Túi", 25000),
    ("Cam túi 1kg", "Thực phẩm tươi", "Túi", 45000),
    ("Táo nhập khẩu túi 1kg", "Thực phẩm tươi", "Túi", 69000),
    ("Nước rửa chén 750ml", "Đồ gia dụng", "Chai", 28000),
    ("Nước giặt túi 2kg", "Đồ gia dụng", "Túi", 98000),
    ("Bột giặt 3kg", "Đồ gia dụng", "Túi", 112000),
    ("Nước lau sàn 1L", "Đồ gia dụng", "Chai", 32000),
    ("Nước xả vải túi 1,8L", "Đồ gia dụng", "Túi", 75000),
    ("Giấy vệ sinh (lốc 10 cuộn)", "Đồ gia dụng", "Lốc", 62000),
    ("Khăn giấy hộp 180 tờ", "Đồ gia dụng", "Hộp", 24000),
    ("Túi rác cuộn lớn", "Đồ gia dụng", "Cuộn", 18000),
    ("Giẻ lau đa năng (gói 3 cái)", "Đồ gia dụng", "Gói", 20000),
    ("Pin AA vỉ 4 viên", "Đồ gia dụng", "Vỉ", 36000),
    ("Bóng đèn LED 9W", "Đồ gia dụng", "Cái", 32000),
    ("Xịt diệt côn trùng chai 600ml", "Đồ gia dụng", "Chai", 55000),
    ("Màng bọc thực phẩm 30m", "Đồ gia dụng", "Cuộn", 28000),
    ("Hộp nhựa đựng thực phẩm 1L", "Đồ gia dụng", "Cái", 35000),
    ("Ly giấy dùng một lần (lốc 50 cái)", "Đồ gia dụng", "Lốc", 22000),
    ("Dầu gội 650g", "Chăm sóc cá nhân", "Chai", 98000),
    ("Dầu xả 650g", "Chăm sóc cá nhân", "Chai", 92000),
    ("Sữa tắm 800g", "Chăm sóc cá nhân", "Chai", 105000),
    ("Xà phòng cục (lốc 3 cục)", "Chăm sóc cá nhân", "Lốc", 36000),
    ("Kem đánh răng 200g", "Chăm sóc cá nhân", "Tuýp", 38000),
    ("Bàn chải đánh răng lông mềm", "Chăm sóc cá nhân", "Cái", 18000),
    ("Nước súc miệng 500ml", "Chăm sóc cá nhân", "Chai", 54000),
    ("Khăn ướt gói 80 tờ", "Chăm sóc cá nhân", "Gói", 32000),
    ("Băng vệ sinh gói 8 miếng", "Chăm sóc cá nhân", "Gói", 22000),
    ("Lăn khử mùi 50ml", "Chăm sóc cá nhân", "Chai", 62000),
    ("Sữa rửa mặt 100g", "Chăm sóc cá nhân", "Tuýp", 78000),
    ("Kem chống nắng 50g", "Chăm sóc cá nhân", "Tuýp", 135000),
    ("Dao cạo râu (vỉ 3 cái)", "Chăm sóc cá nhân", "Vỉ", 45000),
    ("Tăm bông hộp 200 que", "Chăm sóc cá nhân", "Hộp", 12000),
    ("Bông tẩy trang hộp 100 miếng", "Chăm sóc cá nhân", "Hộp", 28000),
]
TET_ITEMS = {"Mứt Tết hộp 500g", "Hộp bánh Tết tổng hợp 600g", "Giò lụa 500g"}
SLOW_ITEMS = {"Sữa bột người lớn 400g", "Yến mạch 500g", "Tiêu đen xay 50g", "Hạt điều rang muối 200g", "Nước yến lon 190ml",
              "Dao cạo râu (vỉ 3 cái)", "Kem chống nắng 50g", "Lăn khử mùi 50ml", "Màng bọc thực phẩm 30m"}
NEW_2025 = {"Sữa hạt 1L", "Nước ép táo 1L", "Hủ tiếu khô 500g", "Snack rong biển gói 30g"}  # first sold from 2025-03-01
DISCONTINUED = {"Kẹo lạc gói 200g": date(2024, 8, 31), "Sữa pha sẵn 110ml (lốc 4 hộp)": date(2024, 11, 30),
                "Mì gói hương vị gà": date(2025, 4, 30), "Bia lon 330ml": date(2025, 6, 30),
                "Bánh quy kem gói 140g": date(2024, 5, 31), "Nui xoắn 400g": date(2024, 12, 31)}
REPRICED = 0.35  # share of items that were 5% cheaper in 2024

HO = [("Nguyễn", 30), ("Trần", 16), ("Lê", 10), ("Phạm", 8), ("Hoàng", 6), ("Huỳnh", 3), ("Phan", 4), ("Vũ", 5),
      ("Đặng", 4), ("Bùi", 5), ("Đỗ", 4), ("Hồ", 2), ("Ngô", 3), ("Dương", 2), ("Lý", 2)]
MIDDLE_M = ["Văn", "Hữu", "Đức", "Quang", "Minh", "Anh", "Công", "Thành", "Ngọc", "Gia", "Xuân", "Đình"]
MIDDLE_F = ["Thị", "Ngọc", "Thu", "Thanh", "Hồng", "Kim", "Bích", "Mai", "Phương", "Khánh", "Diệu", "Thùy"]
GIVEN_M = ["Hùng", "Dũng", "Nam", "Tuấn", "Long", "Khoa", "Phong", "Sơn", "Hải", "Trung", "Bình", "Lâm", "Việt", "Cường", "Đạt",
           "Hiếu", "Kiên", "Thắng", "Tâm", "Huy"]
GIVEN_F = ["Lan", "Hoa", "Linh", "Trang", "Hạnh", "Thảo", "Ngân", "Yến", "Vy", "Nhung", "Huyền", "Hà", "Mai", "Phượng", "Oanh",
           "Quyên", "Chi", "Thư", "Dung", "Loan"]

XLSX_STAMP = (2025, 11, 1, 0, 0, 0)


def money(value: int) -> str:
    """Vietnamese money text: dot as thousands separator (1.250.000)."""
    return f"{value:,}".replace(",", ".")


def _weighted(rng: random.Random, pairs: list[tuple[str, float]]) -> str:
    return rng.choices([p[0] for p in pairs], weights=[p[1] for p in pairs])[0]


def _day_weight(day: date) -> float:
    weight = MONTH_FACTOR[day.month] * (1.0 + 0.00035 * (day - FIRST_DAY).days)
    weight *= {5: 1.25, 6: 1.35}.get(day.weekday(), 1.0)
    tet = TET.get(day.year)
    if tet is not None:
        offset = (tet - day).days
        if 1 <= offset <= 9:
            weight *= 1.8
        elif -3 <= offset <= 0:
            weight *= 0.3
    return weight


def _make_products(rng: random.Random) -> list[dict]:
    products = []
    for index, (name, group, unit, price) in enumerate(CATALOG, start=1):
        cost = max(100, round(price * rng.uniform(0.72, 0.88) / 100) * 100)
        old = round(price * 0.95 / 500) * 500 if rng.random() < REPRICED and price >= 10000 else price
        base = rng.lognormvariate(0, 0.9) * (3 if price < 15000 else 1.5 if price < 40000 else 1.0)
        if name in SLOW_ITEMS:
            base *= 0.03
        products.append({"code": f"SP{index:04d}", "name": name, "group": group, "unit": unit, "cost": cost,
                         "price": price, "old_price": old, "weight": base,
                         "stop": DISCONTINUED.get(name), "launch": date(2025, 3, 1) if name in NEW_2025 else None})
    return products


def _product_weight(product: dict, day: date) -> float:
    name = product["name"]
    if product["stop"] is not None and day > product["stop"]:
        return 0.0
    if product["launch"] is not None and day < product["launch"]:
        return 0.0
    weight = product["weight"]
    if name in TET_ITEMS:
        tet = TET.get(day.year)
        offset = (tet - day).days if tet else 99
        weight *= 12.0 if 1 <= offset <= 12 else 0.03
    return weight


def _name_pool(rng: random.Random, count: int) -> list[str]:
    names: set[str] = set()
    ordered: list[str] = []
    while len(ordered) < count:
        ho = _weighted(rng, [(h, float(w)) for h, w in HO])
        female = rng.random() < 0.55
        middle = rng.choice(MIDDLE_F if female else MIDDLE_M)
        given = rng.choice(GIVEN_F if female else GIVEN_M)
        full = f"{ho} {middle} {given}"
        if full not in names:
            names.add(full)
            ordered.append(full)
    return ordered


def _make_customers(rng: random.Random, count: int) -> list[dict]:
    names = _name_pool(rng, count)
    phones: set[str] = set()
    span = (LAST_DAY - date(2023, 6, 1)).days
    customers = []
    for name in names:
        while True:
            phone = "09" + "".join(str(rng.randrange(10)) for _ in range(8))
            if phone not in phones:
                phones.add(phone)
                break
        created = date(2023, 6, 1) + timedelta(days=int(span * rng.random() ** 1.3))
        vip = rng.random() < 0.12
        customers.append({"name": name, "phone": phone, "province": _weighted(rng, [(p, float(w)) for p, w in PROVINCES]),
                          "tier": "VIP" if vip else "Thành viên", "created": created,
                          "weight": rng.lognormvariate(0, 0.8) * (3.0 if vip else 1.0)})
    customers.sort(key=lambda c: (c["created"], c["name"]))
    for index, customer in enumerate(customers, start=1):
        customer["code"] = f"KH{index:05d}"
    return customers


def _pick_customer(rng: random.Random, customers: list[dict], created_keys: list[date], day: date, max_weight: float) -> dict | None:
    eligible = bisect.bisect_right(created_keys, day)
    if not eligible:
        return None
    for _ in range(50):
        candidate = customers[rng.randrange(eligible)]
        if rng.random() * max_weight <= candidate["weight"]:
            return candidate
    return customers[rng.randrange(eligible)]


def _quantity(rng: random.Random, price: int) -> int:
    roll = rng.random()
    quantity = 1 if roll < 0.60 else 2 if roll < 0.85 else 3 if roll < 0.95 else rng.randint(4, 6)
    if price < 15000 and rng.random() < 0.5:
        quantity += rng.randint(1, 3)
    return quantity


def generate_rows(invoices: int, customers: int, seed: int = SEED) -> dict:
    rng = random.Random(seed)
    products = _make_products(rng)
    customer_rows = _make_customers(rng, customers)
    created_keys = [c["created"] for c in customer_rows]
    max_weight = max(c["weight"] for c in customer_rows)

    days = [FIRST_DAY + timedelta(days=i) for i in range((LAST_DAY - FIRST_DAY).days + 1)]
    day_counts: dict[date, int] = {}
    for day in rng.choices(days, weights=[_day_weight(d) for d in days], k=invoices):
        day_counts[day] = day_counts.get(day, 0) + 1

    hours = sorted(HOUR_WEIGHT)
    hour_weights = [HOUR_WEIGHT[h] for h in hours]
    invoice_rows: list[dict] = []
    detail_rows: list[dict] = []
    number = 0
    for day in days:
        count = day_counts.get(day, 0)
        if not count:
            continue
        cum: list[float] = []
        total = 0.0
        for product in products:
            total += _product_weight(product, day)
            cum.append(total)
        stamps = sorted(datetime(day.year, day.month, day.day, rng.choices(hours, weights=hour_weights)[0], rng.randrange(60))
                        for _ in range(count))
        for stamp in stamps:
            number += 1
            code = f"HD{number:06d}"
            customer = _pick_customer(rng, customer_rows, created_keys, day, max_weight) if rng.random() < 0.60 else None
            lines = rng.choices([1, 2, 3, 4, 5, 6, 7, 8], weights=[14, 20, 22, 18, 12, 8, 4, 2])[0]
            chosen: list[dict] = []
            while len(chosen) < lines:
                pick = products[bisect.bisect_left(cum, rng.random() * total)]
                if pick not in chosen:
                    chosen.append(pick)
            amount = 0
            for pick in chosen:
                price = pick["old_price"] if day.year == 2024 else pick["price"]
                quantity = _quantity(rng, price)
                detail_rows.append({"invoice": code, "product": pick["code"], "quantity": quantity, "price": price,
                                    "amount": quantity * price})
                amount += quantity * price
            vip = customer is not None and customer["tier"] == "VIP"
            discount = 0
            if rng.random() < (0.45 if vip else 0.20):
                discount = min(amount, round(amount * rng.uniform(0.02, 0.10) / 1000) * 1000)
            invoice_rows.append({
                "code": code, "time": stamp, "customer": customer["code"] if customer else "",
                "branch": _weighted(rng, [(b, w) for b, w in BRANCHES]), "channel": _weighted(rng, CHANNELS),
                "status": "Đã hủy" if rng.random() < 0.04 else "Hoàn thành", "discount": discount, "payable": amount - discount})
    return {"products": products, "customers": customer_rows, "invoices": invoice_rows, "details": detail_rows}


def _csv_bytes(rows: list[list[str]]) -> bytes:
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator="\n").writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _xlsx_bytes(products: list[dict]) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Hàng hóa"
    sheet.append(["DANH MỤC HÀNG HÓA"])
    sheet.append([f"Ngày xuất: {EXPORT_DAY}"])
    sheet.append([])
    sheet.append(["Mã hàng", "Tên hàng", "Nhóm hàng", "Đơn vị tính", "Giá vốn", "Giá bán", "Ngừng kinh doanh"])
    for product in products:
        sheet.append([product["code"], product["name"], product["group"], product["unit"], product["cost"], product["price"],
                      "Có" if product["stop"] is not None else "Không"])
        for column in ("E", "F"):
            sheet[f"{column}{sheet.max_row}"].number_format = "#,##0"
    stamp = datetime(2025, 11, 1)
    book.properties.created = stamp
    book.properties.modified = stamp
    book.properties.creator = "Dữ liệu giả lập"
    raw = io.BytesIO()
    book.save(raw)
    # openpyxl stamps the zip entries with the current time: rewrite them with a fixed time so reruns are byte-identical.
    fixed = io.BytesIO()
    with zipfile.ZipFile(raw) as source, zipfile.ZipFile(fixed, "w", zipfile.ZIP_DEFLATED) as target:
        for name in source.namelist():
            info = zipfile.ZipInfo(name, XLSX_STAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            content = source.read(name)
            if name == "docProps/core.xml":  # openpyxl overwrites `modified` with the save time
                content = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*", rb"\g<1>2025-11-01T00:00:00Z", content)
            target.writestr(info, content)
    return fixed.getvalue()


def build_files(invoices: int = 12000, customers: int = 800, seed: int = SEED) -> dict[str, bytes]:
    data = generate_rows(invoices, customers, seed)
    customer_rows = [["Mã KH", "Tên khách hàng", "Điện thoại", "Tỉnh/Thành", "Nhóm khách", "Ngày tạo"]]
    customer_rows += [[c["code"], c["name"], c["phone"], c["province"], c["tier"], c["created"].strftime("%d/%m/%Y")]
                      for c in data["customers"]]
    header = ["Mã HĐ", "Thời gian", "Mã KH", "Chi nhánh", "Kênh bán", "Trạng thái", "Giảm giá", "Khách cần trả"]
    pad = [""] * (len(header) - 1)
    invoice_rows = [["BÁO CÁO HÓA ĐƠN"] + pad, [f"Từ ngày {FIRST_DAY:%d/%m/%Y} đến ngày {LAST_DAY:%d/%m/%Y}"] + pad, [""] * len(header), header]
    invoice_rows += [[i["code"], i["time"].strftime("%d/%m/%Y %H:%M"), i["customer"], i["branch"], i["channel"], i["status"],
                      money(i["discount"]), money(i["payable"])] for i in data["invoices"]]
    invoice_rows.append(["Tổng cộng", "", "", "", "", "", money(sum(i["discount"] for i in data["invoices"])),
                         money(sum(i["payable"] for i in data["invoices"]))])
    detail_rows = [["Mã HĐ", "Mã hàng", "Số lượng", "Đơn giá", "Thành tiền"]]
    detail_rows += [[d["invoice"], d["product"], str(d["quantity"]), money(d["price"]), money(d["amount"])] for d in data["details"]]
    return {"hang_hoa.xlsx": _xlsx_bytes(data["products"]), "khach_hang.csv": _csv_bytes(customer_rows),
            "hoa_don.csv": _csv_bytes(invoice_rows), "chi_tiet_hoa_don.csv": _csv_bytes(detail_rows)}


def write_files(out_dir: Path, invoices: int = 12000, customers: int = 800, seed: int = SEED) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    digests = {}
    for name, content in build_files(invoices, customers, seed).items():
        (out_dir / name).write_bytes(content)
        digests[name] = hashlib.sha256(content).hexdigest()
    return digests


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sinh dữ liệu giả lập cửa hàng tạp hóa (T36)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--invoices", type=int, default=12000)
    parser.add_argument("--customers", type=int, default=800)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args(argv)
    for name, digest in write_files(args.out, args.invoices, args.customers, args.seed).items():
        print(f"{digest}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
