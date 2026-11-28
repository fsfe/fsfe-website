# SPDX-FileCopyrightText: Free Software Foundation Europe e.V. <https://fsfe.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later
from fsfe_website_build.lib.checks import compare_elements
from lxml import etree


class TestCompareElements:
    """Unit tests for the xml comparison function"""

    def identical_elements_test(self) -> None:
        e1 = etree.Element("root")
        e2 = etree.Element("root")
        assert compare_elements(e1, e2) == []

    def wildcard_attributes_deletion_test(self) -> None:
        e1 = etree.Element("root", a="1")
        e2 = etree.Element("root", a="2")
        assert compare_elements(e1, e2, ["//root/@*"]) == []

    def named_attributes_deletion_test(self) -> None:
        e1 = etree.Element("root", a="1")
        e2 = etree.Element("root")
        assert compare_elements(e1, e2, ["//root/@a"]) == []

    def tag_mismatch_test(self) -> None:
        e1 = etree.Element("root")
        e2 = etree.Element("other")
        diff = compare_elements(e1, e2)
        assert len(diff) == 1

    def attribute_delta_test(self) -> None:
        e1 = etree.Element("root", a="1")
        e2 = etree.Element("root", b="1")
        diff = compare_elements(e1, e2)
        assert len(diff) == 1

    def attribute_value_diff_test(self) -> None:
        e1 = etree.Element("root", x="1")
        e2 = etree.Element("root", x="2")
        diff = compare_elements(e1, e2)
        assert len(diff) == 1

    def whitelisted_attribute_ignored_test(self) -> None:
        e1 = etree.Element("root")
        etree.SubElement(e1, "test", x="1")
        e2 = etree.Element("root")
        etree.SubElement(e2, "test", x="2")
        assert compare_elements(e1, e2, ["//*[@x]"]) == []

    def child_count_mismatch_test(self) -> None:
        e1 = etree.Element("root")
        e1.append(etree.Element("a"))
        e2 = etree.Element("root")
        e2.extend([etree.Element("a"), etree.Element("b")])
        diff = compare_elements(e1, e2)
        assert len(diff) == 1

    def deep_path_reporting_test(self) -> None:
        root1 = etree.Element("root")
        root1.append(etree.Element("child"))
        root2 = etree.Element("root")
        root2.append(etree.Element("other"))
        diff = compare_elements(root1, root2)
        assert len(diff) == 1
