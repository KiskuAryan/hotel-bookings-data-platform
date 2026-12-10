{#
  Drops every schema starting with `prefix` (e.g. CI_PR_12 -> CI_PR_12_STAGING, ...).
  Used at the end of a pull-request CI run so test builds don't pile up.
  Refuses any prefix that doesn't start with CI_, so it can never touch dev or prod.

  dbt run-operation drop_ci_schemas --args "{prefix: CI_PR_12}" --target ci
#}
{% macro drop_ci_schemas(prefix) %}
    {% if not prefix or not (prefix | string | upper).startswith('CI_') %}
        {{ exceptions.raise_compiler_error("drop_ci_schemas: prefix must start with CI_, got '" ~ prefix ~ "'") }}
    {% endif %}
    {% set find_schemas %}
        select schema_name
        from {{ target.database }}.information_schema.schemata
        where schema_name like '{{ prefix | upper }}%'
    {% endset %}
    {% for schema_name in run_query(find_schemas).columns[0].values() %}
        {% do run_query('drop schema if exists ' ~ target.database ~ '.' ~ schema_name ~ ' cascade') %}
        {{ log('Dropped schema ' ~ target.database ~ '.' ~ schema_name, info=true) }}
    {% endfor %}
{% endmacro %}
