# Same view name as customers.view.lkml. No model includes both.
view: customers {
  sql_table_name: marketing.contacts ;;

  dimension: id {
    primary_key: yes
    type: number
    sql: ${TABLE}.contact_id ;;
  }

  dimension: campaign {
    type: string
    sql: ${TABLE}.campaign ;;
  }
}
