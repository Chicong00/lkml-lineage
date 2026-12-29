include: "/views/orders.view"

view: +orders {
  measure: average_order {
    type: average
    sql: ${amount} ;;
  }
}
