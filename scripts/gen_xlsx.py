"""Generate a small, valid XLSX fixture for import smoke checks."""

from pathlib import Path

import openpyxl


def main() -> None:
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    worksheet.title = "题目"
    worksheet.append(["type", "content", "option_a", "option_b", "option_c", "option_d", "answer", "tags"])
    worksheet.append(["single", "中国的首都是？", "北京", "上海", "广州", "深圳", "北京", "地理"])
    worksheet.append(["single", "Python中定义函数的关键字是？", "function", "def", "define", "func", "def", "Python基础"])
    worksheet.append(["multiple", "以下哪些是关系型数据库？", "MySQL", "Redis", "MongoDB", "PostgreSQL", "MySQL,PostgreSQL", "数据库"])
    worksheet.append(["judge", "地球是太阳系最大的行星。", "正确", "错误", "", "", "错误", "天文"])
    worksheet.append(["judge", "HTTP是无状态的协议", "正确", "错误", "", "", "正确", "网络基础"])
    worksheet.append(["fill", "Python中获取列表长度的函数是____。", "", "", "", "", "len", "Python基础"])
    worksheet.append(["essay", "请简述 RESTful API 的设计原则。", "", "", "", "", "资源导向、统一接口、无状态", "开发规范"])

    output = Path(__file__).with_name("sample-questions.xlsx")
    workbook.save(output)
    print(f"OK - {output.stat().st_size} bytes")


if __name__ == "__main__":
    main()
