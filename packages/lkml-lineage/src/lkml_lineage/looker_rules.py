"""Every fixed list of Looker keywords in this package, with the page that defines it.

LookML can only be understood by knowing its keywords, so these lists have to be kept up to date
by hand. The pages were read from 2026-12-22 to 2026-12-27. How the keywords are used is explained
in docs/reference/lookml-rules.md.

"Seen in Looker" marks the few rules that Looker's documentation does not give, or gives
differently. They come from a test in a real Looker instance.

DOCS is https://docs.cloud.google.com/looker/docs
"""

from __future__ import annotations

# --- Fields ---

# DOCS/best-practices/error-redefinition-of-field, DOCS/reference/param-field-dimension-group
FIELD_KINDS = frozenset({"dimension", "dimension_group", "measure", "filter", "parameter"})

# DOCS/reference/param-field-dimension-group
# Seen in Looker: without "timeframes" these 18 are shown, although the page says "every
# timeframe option". "raw" is not shown, but ${created_raw} works.
DEFAULT_TIMEFRAMES = (
    *("date", "day_of_month", "day_of_week", "day_of_week_index", "day_of_year"),
    *("hour", "hour_of_day", "minute", "month", "month_name", "month_num"),
    *("quarter", "quarter_of_year", "time", "time_of_day", "week", "week_of_year", "year"),
)
HIDDEN_TIMEFRAME = "raw"
UNNAMED_TIMEFRAME = "yesno"  # its field has the name of the group
INTERVALS = ("second", "minute", "hour", "day", "week", "month", "quarter", "year")

# --- Parameters that name a field ---

# One field, as "field" or "view.field"
FIELD_NAME_PARAMS = {
    "based_on",  # DOCS/reference/param-measure-types, for type: period_over_period
    "based_on_time",  # the same
    "end_location_field",  # DOCS/reference/param-field, for type: distance
    "label_from_parameter",  # DOCS/reference/param-field-label-from-parameter
    "list_field",  # DOCS/reference/param-measure-types
    "order_by_field",  # DOCS/reference/param-field-order-by-field
    "start_location_field",  # DOCS/reference/param-field, for type: distance
    "suggest_dimension",  # DOCS/reference/param-field-suggest-dimension
}
# DOCS/reference/param-field-required-fields
FIELD_NAME_LISTS = {"required_fields"}
# Fields and sets, where "-" leaves one out
FIELD_OR_SET_LISTS = {
    # DOCS/reference/param-field-drill-fields, DOCS/reference/param-view-drill-fields
    "drill_fields",
    # DOCS/reference/param-explore-fields, DOCS/reference/param-explore-join-fields,
    # DOCS/reference/param-view-set
    "fields",
}
# DOCS/reference/param-explore-fields
ALL_FIELDS = "ALL_FIELDS*"
# Blocks with a "field" parameter: DOCS/reference/param-explore-access-filter.
# Not documented: filters: { field: x value: "1" } is an older form of param-field-filters. Its page
# only shows filters: [x: "1"].
FIELD_BLOCKS = {"access_filter", "filters"}
# DOCS/reference/param-explore-always-filter, DOCS/reference/param-explore-conditionally-filter
EXPLORE_FILTER_BLOCKS = {"always_filter", "conditionally_filter"}
# Blocks of an explore that name the fields of a query: DOCS/reference/param-explore-query and, with
# the query in a block of its own, DOCS/reference/param-explore-aggregate-table. The other lists in
# them are "filters" and "sorts".
QUERY_BLOCKS = {"aggregate_table", "query"}
QUERY_FIELD_LISTS = {"dimensions", "measures", "pivots"}
# In the materialization of an aggregate table: DOCS/reference/param-view-increment-key. The other
# keys, such as "partition_keys", name columns of the stored table.
INCREMENT_KEY = "increment_key"
# In these, a name without a view belongs to the explore's own view. For aggregate_table, an example
# on the page of increment_key shows it. The page of "query" does not say it.
OWN_VIEW_BLOCKS = {"aggregate_table", *EXPLORE_FILTER_BLOCKS}
# Joins of the explore, by name: DOCS/reference/param-join-required-joins,
# DOCS/reference/param-explore-always-join
JOIN_LISTS = {"always_join", "required_joins"}
# Blocks that contain more SQL: DOCS/reference/param-field-case and, for "create_process",
# DOCS/reference/param-view-derived-table
SQL_BLOCKS = {"case", "create_process", "when"}

# --- Columns ---

# A dimension or measure without "sql" reads the column that has its name:
# DOCS/reference/param-field-sql. These types do not:
# DOCS/reference/param-dimension-filter-parameter-types, DOCS/reference/param-measure-types
TYPES_WITHOUT_COLUMN = {
    "dimension": {"distance", "duration", "location"},
    "measure": {"count", "list", "period_over_period"},
}
# Parameters that say what a field contains, so that its name does not matter
FIELD_CONTENT = {"case", "sql"}

# --- ${...} ---

# DOCS/sql-and-referring-to-lookml
TABLE = "TABLE"
SQL_TABLE_NAME = "SQL_TABLE_NAME"
# DOCS/reusing-code-with-extends
EXTENDED = "EXTENDED"
EXTENDED_LIST = "EXTENDED*"

# --- extends ---

# DOCS/reusing-code-with-extends: values of parent and child are both kept. The key is the block
# that holds the parameter.
# Seen in Looker: always_filter is not on the page, and the filters of both apply.
ADDITIVE = {
    "dimension": {"action", "filters", "link"},
    "measure": {"action", "filters", "link"},
    "parameter": {"allowed_value"},
    "derived_table": {"bind_filters", "dev_filters", "filters", "sorts"},
    "always_filter": {"filters"},
    "explore": {"access_filter", "aggregate_table", "join", "query"},
}
# They describe the object itself, so a child does not get them.
# DOCS/reusing-code-with-extends, DOCS/lookml-refinements
NOT_INHERITED = {"extends", "extension", "final"}
# Blocks that merge parameter by parameter, besides fields.
# Seen in Looker: always_filter, and a join that parent and child both have.
MERGED_BLOCKS = {"always_filter", "derived_table", "join", "set"}
# Has a name, but a derived table has only one: DOCS/reference/param-view-explore-source
SINGLE_BLOCKS = {"explore_source"}

# --- Derived tables and caching ---

# A derived table with one of these is a PDT: DOCS/reference/param-view-derived-table
PERSISTENCE = {"datagroup_trigger", "interval_trigger", "persist_for", "sql_trigger_value"}
# DOCS/reference/param-view-datagroup-trigger, DOCS/reference/param-explore-persist-with,
# DOCS/reference/param-model-persist-with
DATAGROUP_PARAMS = {"datagroup_trigger", "persist_with"}

# --- Dashboards ---

# DOCS/reference/param-lookml-dashboard and the page of each type of tile, such as
# DOCS/reference/param-lookml-dashboard-table-chart

# Lists of fields in a tile. The other parameters of a tile that name fields are "sorts" (with "asc"
# or "desc" behind the field), "filters", "listen" and the ones below
TILE_FIELD_LISTS = {
    *("dimensions", "fields", "fill_fields", "hidden_fields", "measures", "pivots", "subtotals"),
}
# Custom fields and table calculations of a tile, each with its name under one of these keys
DYNAMIC_FIELDS = "dynamic_fields"
DYNAMIC_FIELD_KINDS = {"dimension", "measure", "table_calculation"}
# Looker expressions: DOCS/creating-looker-expressions
TILE_EXPRESSIONS = {"expression", "filter_expression"}
# Behind a field in an expression, for its total: DOCS/creating-looker-expressions, "Add totals"
TOTALS = (":row_total", ":total")
# Queries inside a tile, each with parameters of its own
MERGED_QUERIES = "merged_queries"
# What a tile queries. Its other parameters say how it looks
TILE_QUERY = {
    *("column_limit", "dynamic_fields", "explore", "filter_expression", "filters", "limit"),
    *("listen", "merged_queries", "model", "query_timezone", "row_total", "sorts", "total"),
    *TILE_FIELD_LISTS,
}
# The value a dashboard filter starts with. Its explore, field and other filters only choose what it
# suggests: #field, #listens_to_filters on the dashboard page
DASHBOARD_FILTER_VALUE = {"default_value"}
DASHBOARD_FILTER_SUGGESTIONS = {"field", "listens_to_filters"}
# Named in Looker's own files, but not described in its documentation
UNDOCUMENTED_TILE_PARAMS = {"hidden_pivots"}
# DOCS/reference/param-manifest-constant
CONSTANT = "@{"

# --- What can change a value ---

# DOCS/reference/param-field, DOCS/reference/param-view, DOCS/reference/param-explore,
# DOCS/reference/param-join. Every other parameter is taken as one that can.
WITHOUT_EFFECT_ON_VALUES = {
    # "Structural Parameters": what they add or remove are fields, which are compared themselves
    *("fields", "intervals", "tags", "timeframes"),
    # "Action and Linking Parameters"
    *("action", "drill_fields", "link"),
    # "Display Parameters"
    *("alias", "alpha_sort", "description", "fields_hidden_by_default", "group_item_label"),
    *("group_label", "hidden", "label", "label_from_parameter", "order_by_field", "query"),
    *("style", "view_label"),
    # "Filter Suggestion Parameters"
    *("allowed_value", "bypass_suggest_restrictions", "full_suggestions", "suggest_dimension"),
    *("suggest_explore", "suggest_persist_for", "suggestable", "suggestions"),
    # "Filter Parameters" that do not filter by themselves
    *("can_filter", "skip_drill_filter"),
    # "Value and Formatting Parameters" and "Visualization Parameters": only the format
    *("allow_fill", "decimals", "format", "html", "map_layer_name", "synonyms"),
    *("value_format", "value_format_name"),
    # "Query Parameters": access, caching and aggregate tables
    *("aggregate_table", "persist_for", "persist_with", "required_access_grants"),
    *DASHBOARD_FILTER_SUGGESTIONS,
}
# DOCS/reference/param-view-derived-table: the others say how the table is stored and rebuilt
DERIVED_TABLE_CONTENT = {"create_process", "sql", "sql_create"}

# --- Liquid: DOCS/liquid-variable-reference ---

# Where a field accepts Liquid, besides the parameters that start with "sql"
LIQUID_PARAMS = {"description", "group_item_label", "group_label", "html", "label", "view_label"}
LIQUID_BLOCKS = {"action", "link"}
# {% parameter NAME %}
LIQUID_NAME_TAGS = {"condition", "date_end", "date_start", "parameter"}
# _filters['view.field'], row['view.field']
LIQUID_FIELD_LOOKUPS = {"_filters", "row"}
LIQUID_OTHER_LOOKUPS = {"_localization", "_user_attributes"}
# {{ value }}, which can also be a field with that name
LIQUID_VALUE = "value"
# The other values of the field itself
LIQUID_OWN_VALUES = {"filterable_value", "link", "linked_value", "rendered_value"}
# What can follow "view.field.". The page: every variable, with an underscore in front
LIQUID_FIELD_VARIABLES = {
    *("_value", "_rendered_value", "_filterable_value", "_link", "_linked_value"),
    *("_parameter_value", "_model", "_view", "_explore", "_field", "_query"),
    *("_in_query", "_is_selected", "_is_filtered"),
}
LIQUID_IN_QUERY = "_in_query"  # also after a view name
# Documented only with a view name in front of the field
LIQUID_SCOPED_VARIABLES = {"_is_filtered", "_is_selected"}

# The Liquid language itself: https://shopify.github.io/liquid
LIQUID_BRANCHES = {"case", "for", "if", "unless"}
LIQUID_SKIPPED = {"comment", "raw"}
LIQUID_ASSIGNMENTS = {"assign", "capture", "for"}
LIQUID_KEYWORDS = {
    *("and", "or", "not", "contains", "in", "true", "false", "nil", "null", "empty", "blank"),
    *("forloop", "limit", "offset", "reversed"),
}
