from decimal import Decimal, ROUND_HALF_UP

def calculate_sku_net_profit(
    price: Decimal,
    cogs: Decimal,
    admin_fee: Decimal = Decimal('0.00'),
    shipping_fee: Decimal = Decimal('0.00'),
    affiliate_commission: Decimal = Decimal('0.00'),
    ads_allocated: Decimal = Decimal('0.00'),
    refund_amount: Decimal = Decimal('0.00')
) -> dict:
    """
    Kalkulasi profit bersih per SKU dengan presisi desimal penuh (NUMERIC(18,2) equivalent).
    Rumus:
      Effective Revenue = Price - Refund Amount
      Total Deductions  = COGS + Admin Fee + Shipping Fee + Affiliate Commission + Ads Allocated
      Net Profit        = Effective Revenue - Total Deductions
      Net Margin (%)    = (Net Profit / Price) * 100 (jika price > 0, else 0.00)
    Semua nilai dibulatkan ke 2 desimal dengan ROUND_HALF_UP. Dilarang memakai float.
    """
    if not isinstance(price, Decimal) or not isinstance(cogs, Decimal):
        raise TypeError("Financial amounts must be decimal.Decimal instances, not float")

    effective_revenue = price - refund_amount
    total_deductions = cogs + admin_fee + shipping_fee + affiliate_commission + ads_allocated
    net_profit = effective_revenue - total_deductions
    
    if price > 0:
        net_margin = (net_profit / price) * Decimal('100')
    else:
        net_margin = Decimal('0.00')

    return {
        "effective_revenue": effective_revenue.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
        "total_deductions": total_deductions.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
        "net_profit": net_profit.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
        "net_margin_percent": net_margin.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    }
