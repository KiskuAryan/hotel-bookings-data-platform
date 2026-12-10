{#
  prod: models go to their own schema exactly (STAGING, INTERMEDIATE, MARTS, AUDIT).
  any other target: prefixed with the target schema (DEV_STAGING, DEV_MARTS, ...),
  so development never overwrites what reports read.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- elif target.name == 'prod' -%}
        {{ custom_schema_name | trim | upper }}
    {%- else -%}
        {{ target.schema }}_{{ custom_schema_name | trim | upper }}
    {%- endif -%}
{%- endmacro %}
