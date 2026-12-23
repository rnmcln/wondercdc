"""wondercdc: request and response rules for the CDC WONDER mortality databases.

The package builds and validates WONDER request documents, parses results
tables from the XML web service and from the interactive request form, checks
responses against what was requested, and computes directly age-standardised
rates.  It does not send requests; see the README for how it fits into an
extraction script.
"""
from .checks import check_echo, check_returned_codes, reconcile
from .encoding import (
                       build_request_xml,
                       bundled_defaults,
                       check_group_by,
                       code_list,
                       complete_request,
                       encode_post_body,
                       form_defaults,
                       request_from_echo,
                       validate_request,
                       years,
)
from .pacing import MinimumInterval
from .parse import (
                       cell_status,
                       parse_count,
                       parse_html_table,
                       parse_interval,
                       parse_number,
                       parse_xml_table,
                       request_echo,
                       response_messages,
                       table_notices,
                       to_int,
)
from .specs import DatasetSpec, load_spec
from .standardise import STANDARD_2000, age_standardised_rate

__version__ = "1.1.1"

__all__ = [
    "build_request_xml", "code_list", "years", "encode_post_body", "validate_request",
    "check_group_by", "form_defaults", "complete_request", "bundled_defaults", "request_from_echo",
    "parse_xml_table", "parse_html_table", "parse_count", "parse_number", "parse_interval",
    "cell_status", "to_int", "request_echo", "response_messages", "table_notices",
    "check_echo", "check_returned_codes", "reconcile",
    "DatasetSpec", "load_spec", "MinimumInterval",
    "STANDARD_2000", "age_standardised_rate",
]
