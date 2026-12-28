include: "/views/orders.view"
include: "/views/customers.view"
include: "/views/employees.view"

explore: orders {
  join: customers {
    type: left_outer
    relationship: many_to_one
    sql_on: ${orders.customer_id} = ${customers.id} ;;
  }
  join: baker {
    from: employees
    type: left_outer
    relationship: many_to_one
    sql_on: ${orders.baker_id} = ${baker.id} ;;
  }
  join: seller {
    from: employees
    type: left_outer
    relationship: many_to_one
    sql_on: ${orders.seller_id} = ${seller.id} ;;
  }
}
