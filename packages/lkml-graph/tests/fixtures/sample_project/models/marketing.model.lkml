connection: "bakery"

include: "/views/orders.view"
include: "/views/marketing_customers.view"
include: "/refinements/orders_marketing.lkml"

explore: orders {
  join: customers {
    type: left_outer
    relationship: many_to_one
    sql_on: ${orders.customer_id} = ${customers.id} ;;
  }
}
