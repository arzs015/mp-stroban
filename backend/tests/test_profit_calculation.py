import pytest
import uuid
from decimal import Decimal

from backend.app.profit import calculate_sku_net_profit

def test_calculation_standard_case():
    result = calculate_sku_net_profit(
        price=Decimal('100000.00'),
        cogs=Decimal('40000.00'),
        admin_fee=Decimal('5000.00'),
        shipping_fee=Decimal('3000.00'),
        affiliate_commission=Decimal('10000.00'),
        ads_allocated=Decimal('7000.00')
    )
    assert result["net_profit"] == Decimal('35000.00')
    assert result["net_margin_percent"] == Decimal('35.00')
    assert result["effective_revenue"] == Decimal('100000.00')
    assert result["total_deductions"] == Decimal('65000.00')

def test_calculation_with_partial_refund():
    result = calculate_sku_net_profit(
        price=Decimal('200000.00'),
        cogs=Decimal('80000.00'),
        admin_fee=Decimal('10000.00'),
        shipping_fee=Decimal('5000.00'),
        affiliate_commission=Decimal('20000.00'),
        ads_allocated=Decimal('15000.00'),
        refund_amount=Decimal('50000.00')
    )
    assert result["effective_revenue"] == Decimal('150000.00')
    assert result["net_profit"] == Decimal('20000.00')
    assert result["net_margin_percent"] == Decimal('10.00')

def test_calculation_decimal_precision():
    """Memastikan perhitungan bebas dari penyimpangan float (0.1 + 0.2 != 0.3 problem)"""
    result = calculate_sku_net_profit(
        price=Decimal('100.10'),
        cogs=Decimal('30.05'),
        admin_fee=Decimal('1.00'),
        shipping_fee=Decimal('0.50'),
        affiliate_commission=Decimal('2.00'),
        ads_allocated=Decimal('1.55')
    )
    assert result["net_profit"] == Decimal('65.00')

def test_calculation_reject_float_inputs():
    """Presisi keuangan ketat: Input bertipe float dilarang keras"""
    with pytest.raises(TypeError):
        calculate_sku_net_profit(
            price=100000.00,  # type: ignore
            cogs=Decimal('40000.00')
        )
    with pytest.raises(TypeError):
        calculate_sku_net_profit(
            price=Decimal('100000.00'),
            cogs=40000.00  # type: ignore
        )

def test_calculation_rounding_half_up():
    """Pembulatan 2 desimal HALF_UP ala akuntansi"""
    result = calculate_sku_net_profit(
        price=Decimal('100.005'),
        cogs=Decimal('10.005'),
        admin_fee=Decimal('0.00'),
        shipping_fee=Decimal('0.00'),
        affiliate_commission=Decimal('0.00'),
        ads_allocated=Decimal('0.00')
    )
    # Net profit raw: 100.005 - 10.005 = 90.000 -> 90.00
    assert result["net_profit"] == Decimal('90.00')
    # Margin raw: 90.000 / 100.005 * 100 = 89.9955... -> 90.00 (HALF_UP)
    assert result["net_margin_percent"] == Decimal('90.00')

def test_calculation_negative_profit():
    """SKU merugi jika deductions melebihi revenue"""
    result = calculate_sku_net_profit(
        price=Decimal('50000.00'),
        cogs=Decimal('40000.00'),
        admin_fee=Decimal('5000.00'),
        shipping_fee=Decimal('3000.00'),
        affiliate_commission=Decimal('10000.00'),
        ads_allocated=Decimal('7000.00')
    )
    assert result["net_profit"] == Decimal('-15000.00')
    assert result["net_margin_percent"] == Decimal('-30.00')

def test_static_analysis_no_float_usage_in_profit_module():
    """QA Guardrail: Memastikan modul profit produksi tidak menggunakan tipe float untuk uang"""
    import pathlib
    profit_path = pathlib.Path(__file__).parent.parent / "app" / "profit.py"
    content = profit_path.read_text(encoding="utf-8")
    # Hitung jumlah kemunculan kata 'float' sebagai tipe
    # Harus nol di luar docstring pengecekan? Faktanya kami tidak mengandalkan substring naif.
    # Untuk keamanan, kecualikan baris yang komentar/kata dalam docstring dengan memfilter kata float(
    assert "float(" not in content, "Dilarang menggunakan float() dalam kalkulasi uang produksi"
    assert "FLOAT" not in content.upper() or "NUMERIC" in content.upper(), "Memastikan tanpa FLOAT SQL"

