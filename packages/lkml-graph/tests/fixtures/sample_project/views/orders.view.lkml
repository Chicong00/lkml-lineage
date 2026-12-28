include: "audit_columns.view"

view: orders {
  extends: [audit_columns]
  sql_table_name: shop.orders ;;

  dimension: id {
    primary_key: yes
    type: number
    sql: ${TABLE}.id ;;
  }

  dimension: customer_id {
    hidden: yes
    type: number
    sql: ${TABLE}.customer_id ;;
  }

  dimension: baker_id {
    hidden: yes
    type: number
    sql: ${TABLE}.baker_id ;;
  }

  dimension: seller_id {
    hidden: yes
    type: number
    sql: ${TABLE}.seller_id ;;
  }

  dimension: amount {
    type: number
    sql: ${TABLE}.amount ;;
  }

  measure: revenue {
    type: sum
    sql: ${amount} ;;
  }
}
