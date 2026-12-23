from pathlib import Path

from app.providers.validation import conflicting_labeled_values, extract_fields

SAMPLES = Path(__file__).resolve().parents[2] / "docs/poster-analysis/samples"


def test_sample_a_stops_subtitle_at_the_next_label():
    raw = (SAMPLES / "A.txt").read_text(encoding="utf-8")
    task = {"rawText": raw}
    fields = extract_fields(task)
    assert fields["title"] == "AI赋能中小企业降本增效"
    assert fields["subtitle"] == "3个抓手，让效率提升看得见"
    assert len(fields["subtitle"]) == 13
    assert task["rawText"] == raw


def test_sample_b_keeps_the_existing_title_and_subtitle():
    fields = extract_fields({"rawText": (SAMPLES / "B.txt").read_text(encoding="utf-8")})
    assert fields["title"] == "AI赋能中小企业降本增效"
    assert fields["subtitle"] == "3个抓手，让效率提升看得见"


def test_label_boundaries_keep_body_punctuation_links_and_bullets():
    body = "报名网址：https://example.test/a:b\n\n- 第一项：带笔记本\n- 第二项。"
    raw = f"• 主标题:校园活动\n\n- 副标题：活动预告\n- 自定义栏目：待补充\n正文：{body}\n时间：14:00"
    fields = extract_fields({"rawText": raw})
    assert fields["title"] == "校园活动"
    assert fields["subtitle"] == "活动预告"
    assert fields["body"] == body
    assert fields["time"] == "14:00"


def test_inline_labels_and_repeated_times_keep_the_existing_conflict_behavior():
    task = {"rawText": "标题：活动。地点:图书馆；时间：14:00。时间:15:00"}
    fields = extract_fields(task)
    assert fields["title"] == "活动"
    assert fields["location"] == "图书馆"
    assert fields["time"] == ""
    assert conflicting_labeled_values(task) == {"time": ("14:00", "15:00")}


def test_unlabeled_source_and_manual_clearing_are_preserved():
    raw = "报名方式：到场登记\n- 自带纸笔"
    assert extract_fields({"rawText": raw})["body"] == raw
    fields = extract_fields({
        "rawText": "标题：原题\n副标题：旧副标题",
        "fields": {"title": "人工改写", "subtitle": ""},
        "userEditedFields": ["title", "subtitle"],
    })
    assert fields["title"] == "人工改写"
    assert fields["subtitle"] == ""
