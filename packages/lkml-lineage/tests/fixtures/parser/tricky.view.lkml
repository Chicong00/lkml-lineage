include: "/views/**/*.view.lkml"

## Bakery orders. The braces and quotes below must not confuse the parser: } " {
view: orders {
  # sql_table_name: old.orders ;; }
  derived_table: {
    persist_for: "24 hours"
    sql: SELECT *, REGEXP_CONTAINS(code, r'^[A-Z]{3}"\d{8}$') AS ok
      FROM `@{project}.shop.orders` -- a lone ; and a } here
      WHERE kind = 'CAKE';;
  }

  dimension: id { primary_key: yes type: number sql: ${TABLE}.id ;; } # } trailing

  dimension: status {
    label: "Status }
      {% if x._value == 'a' %} open { {% endif %}"
    case: {
      when: { label: "Open" sql: ${TABLE}.s = 'O' ;; }
      else: "Other"
    }
    link: { label: "One" url: "https://example.com/1" }
    link: { label: "Two" url: "https://example.com/{{ value }}" }
  }

  dimension_group: created {
    type: time
    timeframes: [
      raw,
      date
    ]
    sql: ${TABLE}.created_at
      ;;
  }

  measure: open_count {
    type: count
    filters: [status: "Open", id: ">0"]
  }
}

# A second view in the same file
view: big_orders {
  extends: [orders]
}

view: +orders {}
