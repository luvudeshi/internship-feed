import pytest

from internfeed.filter import intern_reason


@pytest.mark.parametrize("title,desc,signal,expected", [
    ("Software Engineer Intern (2027)", "", None, "title"),
    ("Product Manager Intern (2027)", "", None, "title"),
    ("Forward Deployed Software Engineer, Internship", "", None, "title"),
    ("Software Engineering Co-op", "", None, "title"),
    ("Senior Manager, Platform", "", None, None),
    ("Staff Engineer", "this internship", None, None),
    ("High School Internship, Software Engineering (Summer 2027)", "", None, None),
    ("New Grad Software Engineer", "", None, None),
    ("Deployment Strategist", "", "Internship", "signal"),
    ("Summer Analyst, Quant Research", "", None, "title"),
    ("Software Engineer, Early Talent", "During this internship you will ship code.", None, "description"),
    ("Research Engineer, Student Programs", "Join our 12-week summer program.", None, "description"),
    ("Software Engineer", "Many of our former interns now lead teams.", None, None),
    ("Software Engineer", "", None, None),
])
def test_intern_reason(title, desc, signal, expected):
    assert intern_reason(title, desc, signal) == expected
