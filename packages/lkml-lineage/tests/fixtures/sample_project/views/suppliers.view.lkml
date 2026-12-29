# Not included by any model
view: suppliers {
  sql_table_name: shop.suppliers ;;

  dimension: id {
    primary_key: yes
    type: number
    sql: ${TABLE}.id ;;
  }
}
