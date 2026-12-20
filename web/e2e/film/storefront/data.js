// Fern & Co's sales, in thousands of dollars a month. Made up for the mifal homepage film.
window.SALES = {
  months: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
  thisYear: 2026,
  revenue: {
    2026: [92, 98, 141, 189, 212, 176, 148, 139, 151, 163, 172, 158],
    2025: [81, 85, 118, 160, 171, 150, 129, 118, 127, 138, 149, 137],
  },
  // a region's share of each month, and how its season leans (north peaks later, south earlier)
  regions: [
    { id: 'north', name: 'North', share: 0.34, lean: 0.06 },
    { id: 'east', name: 'East', share: 0.27, lean: 0.0 },
    { id: 'south', name: 'South', share: 0.22, lean: -0.07 },
    { id: 'west', name: 'West', share: 0.17, lean: 0.02 },
  ],
  totals: { orders: 24310, returning: 0.41, refunds: 0.019 },
  // growth: revenue against 2025; trend: units a month, in hundreds
  products: [
    { name: 'Monstera deliciosa', units: 3120, revenue: 218.4, growth: 0.24, trend: [14, 15, 19, 24, 27, 23, 20, 19, 21, 22, 24, 25] },
    { name: 'Fiddle-leaf fig', units: 2480, revenue: 198.4, growth: 0.12, trend: [15, 15, 17, 21, 23, 20, 18, 17, 18, 19, 20, 19] },
    { name: 'Snake plant', units: 4050, revenue: 141.8, growth: 0.31, trend: [9, 10, 12, 14, 16, 15, 15, 15, 16, 17, 19, 20] },
    { name: 'Terracotta pot, 20 cm', units: 6900, revenue: 96.6, growth: 0.08, trend: [8, 8, 11, 14, 15, 12, 10, 10, 10, 10, 11, 11] },
    { name: 'Marble Queen pothos', units: 3600, revenue: 90.0, growth: 0.19, trend: [6, 7, 8, 10, 11, 10, 9, 9, 10, 10, 11, 11] },
    { name: 'Self-watering planter', units: 1240, revenue: 86.8, growth: 0.42, trend: [4, 5, 5, 7, 8, 8, 9, 9, 10, 11, 12, 13] },
    { name: 'Olive tree, 1.2 m', units: 540, revenue: 81.0, growth: -0.06, trend: [9, 9, 10, 10, 9, 8, 8, 7, 7, 6, 6, 6] },
    { name: 'Brass mister', units: 2210, revenue: 44.2, growth: 0.03, trend: [3.2, 3.3, 3.8, 4.3, 4.5, 4.1, 3.7, 3.6, 3.8, 3.9, 4.1, 4.0] },
  ],
}
