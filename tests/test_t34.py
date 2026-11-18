from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
import yaml
from openpyxl import Workbook

from viqa.workspaces import SourceFile, import_workspace

VN_NOTE = "(đọc theo định dạng số Việt Nam)"


def load(tmp_path: Path, name: str, content: bytes | str | None = None, workbook: Workbook | None = None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / ("src_" + name)
    if workbook is not None:
        workbook.save(path)
    else:
        path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    root = tmp_path / "ws"
    workspace = import_workspace([SourceFile(path, name)], root, "t34")
    directory = root / workspace["id"]
    manifest = yaml.safe_load((directory / "manifest.yaml").read_text(encoding="utf-8"))
    con = duckdb.connect(str(directory / "data.duckdb"), read_only=True)
    table = workspace["tables"][0]["name"]
    return con, table, manifest["tables"][table]


def column_info(con, table: str) -> dict[str, str]:
    return {row[0]: row[1] for row in con.execute(f"DESCRIBE {table}").fetchall()}


def values(con, table: str, column: str) -> list:
    return [row[0] for row in con.execute(f"SELECT {column} FROM {table}").fetchall()]


def test_dot_thousands_become_bigint(tmp_path):
    con, table, meta = load(tmp_path, "a.csv", "Mã,Đơn giá\nA,50.000\nB,120.000\nC,85.500\n")
    assert column_info(con, table)["don_gia"] == "BIGINT"
    assert values(con, table, "don_gia") == [50000, 120000, 85500]
    assert meta["columns"]["don_gia"] == f'Cột "Đơn giá" {VN_NOTE}'
    assert meta["columns"]["ma"] == 'Cột "Mã"'


def test_sum_of_thousands_column(tmp_path):
    con, table, _ = load(tmp_path, "a.csv", "Mã,Thành tiền\nA,1.250.000\nB,980.000\nC,2.100.500\n")
    assert column_info(con, table)["thanh_tien"] == "BIGINT"
    assert con.execute(f"SELECT SUM(thanh_tien) FROM {table}").fetchone()[0] == 4330500


def test_decimal_comma_becomes_double(tmp_path):
    con, table, meta = load(tmp_path, "a.csv", 'Mã,Tỷ lệ\nA,"12,5"\nB,"7,25"\n')
    assert column_info(con, table)["ty_le"] == "DOUBLE"
    assert values(con, table, "ty_le") == [12.5, 7.25]
    assert VN_NOTE in meta["columns"]["ty_le"]


def test_currency_suffixes(tmp_path):
    con, table, meta = load(tmp_path, "a.csv", "Mã,Giá\nA,50.000 đ\nB,1.200.000₫\nC,75.000 VNĐ\nD,\n")
    assert column_info(con, table)["gia"] == "BIGINT"
    assert values(con, table, "gia") == [50000, 1200000, 75000, None]
    assert VN_NOTE in meta["columns"]["gia"]


def test_dot_decimals_untouched(tmp_path):
    con, table, meta = load(tmp_path, "a.csv", "Mã,Khối lượng\nA,1.5\nB,12.75\n")
    assert column_info(con, table)["khoi_luong"] == "DOUBLE"
    assert values(con, table, "khoi_luong") == [1.5, 12.75]
    assert meta["columns"]["khoi_luong"] == 'Cột "Khối lượng"'


def test_plain_integers_untouched(tmp_path):
    con, table, meta = load(tmp_path, "a.csv", "Mã,Số lượng\nA,3\nB,12\n")
    assert column_info(con, table)["so_luong"] == "BIGINT"
    assert values(con, table, "so_luong") == [3, 12]
    assert meta["columns"]["so_luong"] == 'Cột "Số lượng"'


def test_us_thousands_become_double(tmp_path):  # T55a: US thousands are numbers now
    con, table, meta = load(tmp_path, "a.csv", 'Mã,Tiền\nA,"1,234.50"\nB,"2,000.25"\n')
    assert column_info(con, table)["tien"] == "DOUBLE"
    assert values(con, table, "tien") == [1234.5, 2000.25]
    assert meta["columns"]["tien"] == 'Cột "Tiền"'


def test_dates_are_day_first(tmp_path):
    con, table, _ = load(tmp_path, "a.csv", "Mã,Ngày\nA,03/04/2025\nB,11/12/2025\n")
    assert [str(v) for v in values(con, table, "ngay")] == ["2025-04-03", "2025-12-11"]
    assert column_info(con, table)["ngay"] == "DATE"


def test_all_small_dates_still_day_first(tmp_path):
    con, table, _ = load(tmp_path, "a.csv", "Mã,Ngày\nA,03/04/2025\nB,05/06/2025\nC,01/02/2025\n")
    assert [str(v) for v in values(con, table, "ngay")] == ["2025-04-03", "2025-06-05", "2025-02-01"]


def test_dates_with_hour_minute_only(tmp_path):
    con, table, _ = load(tmp_path, "a.csv", "Mã,Ngày\nA,03/04/2025 10:30\nB,05/06/2025 11:00\n")
    assert column_info(con, table)["ngay"] == "TIMESTAMP"
    assert str(values(con, table, "ngay")[0]) == "2025-04-03 10:30:00"


def make_sheet(rows):
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    return book


def test_xlsx_extra_header_rows_and_total(tmp_path):
    book = make_sheet([
        ["BÁO CÁO BÁN HÀNG"],
        ["Từ ngày 01/03/2025 đến ngày 31/03/2025"],
        [],
        ["Sản phẩm", "Số lượng", "Thành tiền"],
        ["Áo", 2, "1.250.000"],
        ["Quần", 3, "980.000"],
        ["Tổng cộng", None, "2.230.000"],
    ])
    con, table, meta = load(tmp_path, "bc.xlsx", workbook=book)
    assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 2
    assert list(column_info(con, table)) == ["san_pham", "so_luong", "thanh_tien"]
    assert con.execute(f"SELECT SUM(thanh_tien) FROM {table}").fetchone()[0] == 2230000
    assert meta["description_vi"].endswith("; bỏ 2 dòng tiêu đề phía trên và 1 dòng tổng ở cuối")
    assert VN_NOTE in meta["columns"]["thanh_tien"]


CSV_MESSY = (
    "BÁO CÁO BÁN HÀNG,,\n"
    "Từ ngày 01/03/2025 đến ngày 31/03/2025,,\n"
    "Sản phẩm,Số lượng,Thành tiền\n"
    'Áo,2,"1.250.000"\n'
    "Quần,3,980.000\n"
    "Tổng cộng,,2.230.000\n"
)


def test_csv_extra_header_rows_and_total(tmp_path):
    con, table, meta = load(tmp_path, "bc.csv", CSV_MESSY)
    assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 2
    assert list(column_info(con, table)) == ["san_pham", "so_luong", "thanh_tien"]
    assert con.execute(f"SELECT SUM(thanh_tien) FROM {table}").fetchone()[0] == 2230000
    assert meta["description_vi"] == (
        'Dữ liệu tải lên từ file "bc.csv"; bỏ 2 dòng tiêu đề phía trên và 1 dòng tổng ở cuối'
    )


def test_csv_only_extra_title_rows(tmp_path):
    con, table, meta = load(tmp_path, "bc.csv", "BÁO CÁO\nSản phẩm,Số lượng\nÁo,2\nQuần,3\n")
    assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 2
    assert meta["description_vi"].endswith("; bỏ 1 dòng tiêu đề phía trên")


def test_clean_file_is_unchanged(tmp_path):
    con, table, meta = load(tmp_path, "sach.csv", "Sản phẩm,Số lượng,Giá\nÁo,2,1.5\nQuần,3,2.5\n")
    assert meta["description_vi"] == 'Dữ liệu tải lên từ file "sach.csv"'
    assert column_info(con, table) == {"san_pham": "VARCHAR", "so_luong": "BIGINT", "gia": "DOUBLE"}
    assert meta["columns"] == {
        "san_pham": 'Cột "Sản phẩm"', "so_luong": 'Cột "Số lượng"', "gia": 'Cột "Giá"',
    }


def test_total_row_is_dropped_only_when_sparse(tmp_path):
    con, table, meta = load(tmp_path, "t.csv", "Sản phẩm,Số lượng,Giá\nÁo,2,1.5\nQuần,3,2.5\nTổng cộng,5,\n")
    assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 2
    assert meta["description_vi"].endswith("; bỏ 1 dòng tổng ở cuối")
    # A row starting with "Tổng" that fills every column is data, not a total.
    con, table, meta = load(tmp_path / "b", "t.csv", "Sản phẩm,Số lượng,Giá\nÁo,2,1.5\nTổng hợp,5,2.5\n")
    assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 2
    assert meta["description_vi"] == 'Dữ liệu tải lên từ file "t.csv"'


@pytest.mark.parametrize(
    "content",
    [
        "id,ten,ngay,gia,ty_le\n1,An,2025-01-02,10.5,0.5\n2,Binh,2025-02-03,20.25,1.5\n",
        "order_id,customer_id,price\na1,c1,10\na2,c2,20\n",
        "ma,ten\n001,Cong ty A\n002,Tong Hop\n",
    ],
)
def test_clean_files_keep_types_and_descriptions(tmp_path, content):
    con, table, meta = load(tmp_path, "x.csv", content)
    path = (tmp_path / "src_x.csv").as_posix()
    expected = duckdb.connect().execute(
        f"DESCRIBE SELECT * FROM read_csv('{path}', header=true, auto_detect=true, sample_size=-1)"
    ).fetchall()
    assert [row[1] for row in con.execute(f"DESCRIBE {table}").fetchall()] == [row[1] for row in expected]
    assert meta["description_vi"] == 'Dữ liệu tải lên từ file "x.csv"'
    assert all(VN_NOTE not in text for text in meta["columns"].values())


def test_sparse_title_row_is_not_the_header(tmp_path):
    content = "Cửa hàng:,Hà Nội,,,\nSản phẩm,Số lượng,Giá,Kho,Ghi chú\nÁo,2,10,A,x\nQuần,3,20,B,y\n"
    con, table, meta = load(tmp_path, "s.csv", content)
    assert list(column_info(con, table)) == ["san_pham", "so_luong", "gia", "kho", "ghi_chu"]
    assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 2
    assert meta["description_vi"].endswith("; bỏ 1 dòng tiêu đề phía trên")


def test_sparse_company_row_is_kept_csv(tmp_path):
    content = "Sản phẩm,Số lượng,Giá\nÁo,2,10\nCông ty ABC,,\n"
    con, table, meta = load(tmp_path, "k.csv", content)
    assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 2
    assert meta["description_vi"] == 'Dữ liệu tải lên từ file "k.csv"'


def test_sparse_company_row_is_kept_xlsx(tmp_path):
    book = make_sheet([["Sản phẩm", "Số lượng", "Giá"], ["Áo", 2, 10], ["Tổng đài ABC", None, None]])
    con, table, meta = load(tmp_path, "k.xlsx", workbook=book)
    assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 2
    assert "dòng tổng" not in meta["description_vi"]


@pytest.mark.parametrize("label", ["Tổng cộng (VNĐ)", "Cộng:", "TỔNG", "Total"])
def test_total_label_variants_are_dropped(tmp_path, label):
    content = f"Sản phẩm,Số lượng,Giá\nÁo,2,10\n{label},,20\n"
    con, table, meta = load(tmp_path, "d.csv", content)
    assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 1
    assert meta["description_vi"].endswith("1 dòng tổng ở cuối")


def test_comma_with_three_digits_is_a_thousands_separator(tmp_path):  # T55f
    con, table, _ = load(tmp_path, "a.csv", 'Kênh,Số video\nA,"17,317"\nB,523\nC,"1,204"\n')
    assert column_info(con, table)["so_video"] == "BIGINT"
    assert values(con, table, "so_video") == [17317, 523, 1204]


def test_two_commas_are_always_thousands(tmp_path):  # T55f
    con, table, _ = load(tmp_path, "a.csv", 'Kênh,Số\nA,"1,234,567"\nB,"12,5"\n'.replace('"12,5"', "9"))
    assert values(con, table, "so") == [1234567, 9]


def test_a_decimal_comma_stays_a_decimal(tmp_path):  # T55f
    con, table, _ = load(tmp_path, "a.csv", 'Mã,Tỷ lệ\nA,"3,5"\nB,"12,75"\n')
    assert column_info(con, table)["ty_le"] == "DOUBLE"
    assert values(con, table, "ty_le") == [3.5, 12.75]
    mixed = load(tmp_path / "m", "a.csv", 'Mã,Số\nA,"17,317"\nB,"3,5"\n')
    assert values(mixed[0], mixed[1], "so") == [17.317, 3.5]


def test_a_dot_in_the_column_keeps_the_vietnamese_reading(tmp_path):  # T55f
    con, table, _ = load(tmp_path, "a.csv", 'Mã,Số\nA,"1.234"\nB,"2,500"\n')
    assert values(con, table, "so") == [1234.0, 2.5]
