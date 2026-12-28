include: "./audit_columns.view.lkml"

view: customers {
  extends: [audit_columns]
  sql_table_name: shop.customers ;;

  dimension: id {
    primary_key: yes
    type: number
    sql: ${TABLE}.id ;;
  }

  dimension: name {
    type: string
    sql: ${TABLE}.name ;;
  }
}
