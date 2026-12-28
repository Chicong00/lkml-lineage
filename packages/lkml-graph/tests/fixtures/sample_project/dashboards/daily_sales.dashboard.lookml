- dashboard: daily_sales
  title: Daily sales
  layout: newspaper
  elements:
  - name: revenue
    model: sales
    explore: orders
    type: looker_line
    fields: [orders.created_date, orders.revenue]
