"""单位换算函数库。

每个函数接收一个数值，返回换算后的数值；函数名即换算方向。
CONVERSIONS 收录全部函数，convert(name, value) 按名称调用。
"""

from collections.abc import Callable


def meters_to_kilometers(value: float) -> float:
    """把米换算成千米。

    Args:
        value: 米数值。

    Returns:
        对应的千米数值。
    """
    return value * 0.001


def kilometers_to_meters(value: float) -> float:
    """把千米换算成米。

    Args:
        value: 千米数值。

    Returns:
        对应的米数值。
    """
    return value * 1000.0


def meters_to_centimeters(value: float) -> float:
    """把米换算成厘米。

    Args:
        value: 米数值。

    Returns:
        对应的厘米数值。
    """
    return value * 100.0


def centimeters_to_meters(value: float) -> float:
    """把厘米换算成米。

    Args:
        value: 厘米数值。

    Returns:
        对应的米数值。
    """
    return value * 0.01


def meters_to_millimeters(value: float) -> float:
    """把米换算成毫米。

    Args:
        value: 米数值。

    Returns:
        对应的毫米数值。
    """
    return value * 1000.0


def millimeters_to_meters(value: float) -> float:
    """把毫米换算成米。

    Args:
        value: 毫米数值。

    Returns:
        对应的米数值。
    """
    return value * 0.001


def meters_to_feet(value: float) -> float:
    """把米换算成英尺。

    Args:
        value: 米数值。

    Returns:
        对应的英尺数值。
    """
    return value * 3.280839895013123


def feet_to_meters(value: float) -> float:
    """把英尺换算成米。

    Args:
        value: 英尺数值。

    Returns:
        对应的米数值。
    """
    return value * 0.3048


def meters_to_inches(value: float) -> float:
    """把米换算成英寸。

    Args:
        value: 米数值。

    Returns:
        对应的英寸数值。
    """
    return value * 39.37007874015748


def inches_to_meters(value: float) -> float:
    """把英寸换算成米。

    Args:
        value: 英寸数值。

    Returns:
        对应的米数值。
    """
    return value * 0.0254


def meters_to_yards(value: float) -> float:
    """把米换算成码。

    Args:
        value: 米数值。

    Returns:
        对应的码数值。
    """
    return value * 1.0936132983377078


def yards_to_meters(value: float) -> float:
    """把码换算成米。

    Args:
        value: 码数值。

    Returns:
        对应的米数值。
    """
    return value * 0.9144


def meters_to_miles(value: float) -> float:
    """把米换算成英里。

    Args:
        value: 米数值。

    Returns:
        对应的英里数值。
    """
    return value * 0.0006213711922373339


def miles_to_meters(value: float) -> float:
    """把英里换算成米。

    Args:
        value: 英里数值。

    Returns:
        对应的米数值。
    """
    return value * 1609.344


def meters_to_nautical_miles(value: float) -> float:
    """把米换算成海里。

    Args:
        value: 米数值。

    Returns:
        对应的海里数值。
    """
    return value * 0.0005399568034557236


def nautical_miles_to_meters(value: float) -> float:
    """把海里换算成米。

    Args:
        value: 海里数值。

    Returns:
        对应的米数值。
    """
    return value * 1852.0


def kilometers_to_millimeters(value: float) -> float:
    """把千米换算成毫米。

    Args:
        value: 千米数值。

    Returns:
        对应的毫米数值。
    """
    return value * 1000000.0


def millimeters_to_kilometers(value: float) -> float:
    """把毫米换算成千米。

    Args:
        value: 毫米数值。

    Returns:
        对应的千米数值。
    """
    return value * 1e-06


def kilograms_to_grams(value: float) -> float:
    """把千克换算成克。

    Args:
        value: 千克数值。

    Returns:
        对应的克数值。
    """
    return value * 1000.0


def grams_to_kilograms(value: float) -> float:
    """把克换算成千克。

    Args:
        value: 克数值。

    Returns:
        对应的千克数值。
    """
    return value * 0.001


def kilograms_to_pounds(value: float) -> float:
    """把千克换算成磅。

    Args:
        value: 千克数值。

    Returns:
        对应的磅数值。
    """
    return value * 2.2046226218487757


def pounds_to_kilograms(value: float) -> float:
    """把磅换算成千克。

    Args:
        value: 磅数值。

    Returns:
        对应的千克数值。
    """
    return value * 0.45359237


def kilograms_to_ounces(value: float) -> float:
    """把千克换算成盎司。

    Args:
        value: 千克数值。

    Returns:
        对应的盎司数值。
    """
    return value * 35.27396194958041


def ounces_to_kilograms(value: float) -> float:
    """把盎司换算成千克。

    Args:
        value: 盎司数值。

    Returns:
        对应的千克数值。
    """
    return value * 0.028349523125


def kilograms_to_stones(value: float) -> float:
    """把千克换算成英石。

    Args:
        value: 千克数值。

    Returns:
        对应的英石数值。
    """
    return value * 0.1574730444177697


def stones_to_kilograms(value: float) -> float:
    """把英石换算成千克。

    Args:
        value: 英石数值。

    Returns:
        对应的千克数值。
    """
    return value * 6.35029318


def kilograms_to_jin(value: float) -> float:
    """把千克换算成市斤。

    Args:
        value: 千克数值。

    Returns:
        对应的市斤数值。
    """
    return value * 2.0


def jin_to_kilograms(value: float) -> float:
    """把市斤换算成千克。

    Args:
        value: 市斤数值。

    Returns:
        对应的千克数值。
    """
    return value * 0.5


def grams_to_ounces(value: float) -> float:
    """把克换算成盎司。

    Args:
        value: 克数值。

    Returns:
        对应的盎司数值。
    """
    return value * 0.035273961949580414


def celsius_to_fahrenheit(value: float) -> float:
    """把摄氏度换算成华氏度。

    Args:
        value: 摄氏度数值。

    Returns:
        对应的华氏度数值。
    """
    return value * 9 / 5 + 32


def fahrenheit_to_celsius(value: float) -> float:
    """把华氏度换算成摄氏度。

    Args:
        value: 华氏度数值。

    Returns:
        对应的摄氏度数值。
    """
    return (value - 32) * 5 / 9


def celsius_to_kelvin(value: float) -> float:
    """把摄氏度换算成开尔文。

    Args:
        value: 摄氏度数值。

    Returns:
        对应的开尔文数值。
    """
    return value + 273.15


def kelvin_to_celsius(value: float) -> float:
    """把开尔文换算成摄氏度。

    Args:
        value: 开尔文数值。

    Returns:
        对应的摄氏度数值。
    """
    return value - 273.15


def fahrenheit_to_kelvin(value: float) -> float:
    """把华氏度换算成开尔文。

    Args:
        value: 华氏度数值。

    Returns:
        对应的开尔文数值。
    """
    return (value + 459.67) * 9 / 5


def kelvin_to_fahrenheit(value: float) -> float:
    """把开尔文换算成华氏度。

    Args:
        value: 开尔文数值。

    Returns:
        对应的华氏度数值。
    """
    return value * 9 / 5 - 459.67


def ounces_to_grams(value: float) -> float:
    """把盎司换算成克。

    Args:
        value: 盎司数值。

    Returns:
        对应的克数值。
    """
    return value * 28.349523125


def liters_to_milliliters(value: float) -> float:
    """把升换算成毫升。

    Args:
        value: 升数值。

    Returns:
        对应的毫升数值。
    """
    return value * 1000.0


def milliliters_to_liters(value: float) -> float:
    """把毫升换算成升。

    Args:
        value: 毫升数值。

    Returns:
        对应的升数值。
    """
    return value * 0.001


def liters_to_us_gallons(value: float) -> float:
    """把升换算成美制加仑。

    Args:
        value: 升数值。

    Returns:
        对应的美制加仑数值。
    """
    return value * 0.26417205235814845


def us_gallons_to_liters(value: float) -> float:
    """把美制加仑换算成升。

    Args:
        value: 美制加仑数值。

    Returns:
        对应的升数值。
    """
    return value * 3.785411784


def liters_to_us_cups(value: float) -> float:
    """把升换算成美制杯。

    Args:
        value: 升数值。

    Returns:
        对应的美制杯数值。
    """
    return value * 4.226752837730375


def us_cups_to_liters(value: float) -> float:
    """把美制杯换算成升。

    Args:
        value: 美制杯数值。

    Returns:
        对应的升数值。
    """
    return value * 0.2365882365


def liters_to_cubic_meters(value: float) -> float:
    """把升换算成立方米。

    Args:
        value: 升数值。

    Returns:
        对应的立方米数值。
    """
    return value * 0.001


def cubic_meters_to_liters(value: float) -> float:
    """把立方米换算成升。

    Args:
        value: 立方米数值。

    Returns:
        对应的升数值。
    """
    return value * 1000.0


def milliliters_to_us_cups(value: float) -> float:
    """把毫升换算成美制杯。

    Args:
        value: 毫升数值。

    Returns:
        对应的美制杯数值。
    """
    return value * 0.004226752837730375


def us_cups_to_milliliters(value: float) -> float:
    """把美制杯换算成毫升。

    Args:
        value: 美制杯数值。

    Returns:
        对应的毫升数值。
    """
    return value * 236.5882365


def square_meters_to_hectares(value: float) -> float:
    """把平方米换算成公顷。

    Args:
        value: 平方米数值。

    Returns:
        对应的公顷数值。
    """
    return value * 0.0001


def hectares_to_square_meters(value: float) -> float:
    """把公顷换算成平方米。

    Args:
        value: 公顷数值。

    Returns:
        对应的平方米数值。
    """
    return value * 10000.0


def square_meters_to_acres(value: float) -> float:
    """把平方米换算成英亩。

    Args:
        value: 平方米数值。

    Returns:
        对应的英亩数值。
    """
    return value * 0.0002471053814671653


def acres_to_square_meters(value: float) -> float:
    """把英亩换算成平方米。

    Args:
        value: 英亩数值。

    Returns:
        对应的平方米数值。
    """
    return value * 4046.8564224


def square_meters_to_mu(value: float) -> float:
    """把平方米换算成亩。

    Args:
        value: 平方米数值。

    Returns:
        对应的亩数值。
    """
    return value * 0.0014999999999999248


def mu_to_square_meters(value: float) -> float:
    """把亩换算成平方米。

    Args:
        value: 亩数值。

    Returns:
        对应的平方米数值。
    """
    return value * 666.6666666667


def square_meters_to_square_feet(value: float) -> float:
    """把平方米换算成平方英尺。

    Args:
        value: 平方米数值。

    Returns:
        对应的平方英尺数值。
    """
    return value * 10.763910416709722


def square_feet_to_square_meters(value: float) -> float:
    """把平方英尺换算成平方米。

    Args:
        value: 平方英尺数值。

    Returns:
        对应的平方米数值。
    """
    return value * 0.09290304


def hectares_to_mu(value: float) -> float:
    """把公顷换算成亩。

    Args:
        value: 公顷数值。

    Returns:
        对应的亩数值。
    """
    return value * 14.999999999999249


def mu_to_hectares(value: float) -> float:
    """把亩换算成公顷。

    Args:
        value: 亩数值。

    Returns:
        对应的公顷数值。
    """
    return value * 0.06666666666667001


def mps_to_kmh(value: float) -> float:
    """把米每秒换算成千米每小时。

    Args:
        value: 米每秒数值。

    Returns:
        对应的千米每小时数值。
    """
    return value * 3.5999999999999996


def kmh_to_mps(value: float) -> float:
    """把千米每小时换算成米每秒。

    Args:
        value: 千米每小时数值。

    Returns:
        对应的米每秒数值。
    """
    return value * 0.2777777777777778


def mps_to_mph(value: float) -> float:
    """把米每秒换算成英里每小时。

    Args:
        value: 米每秒数值。

    Returns:
        对应的英里每小时数值。
    """
    return value * 2.2369362920544025


def mph_to_mps(value: float) -> float:
    """把英里每小时换算成米每秒。

    Args:
        value: 英里每小时数值。

    Returns:
        对应的米每秒数值。
    """
    return value * 0.44704


def mps_to_knots(value: float) -> float:
    """把米每秒换算成节。

    Args:
        value: 米每秒数值。

    Returns:
        对应的节数值。
    """
    return value * 1.9438444924406046


def knots_to_mps(value: float) -> float:
    """把节换算成米每秒。

    Args:
        value: 节数值。

    Returns:
        对应的米每秒数值。
    """
    return value * 0.5144444444444445


def kmh_to_knots(value: float) -> float:
    """把千米每小时换算成节。

    Args:
        value: 千米每小时数值。

    Returns:
        对应的节数值。
    """
    return value * 0.5399568034557235


def knots_to_kmh(value: float) -> float:
    """把节换算成千米每小时。

    Args:
        value: 节数值。

    Returns:
        对应的千米每小时数值。
    """
    return value * 1.852


CONVERSIONS: dict[str, Callable[[float], float]] = {
    "meters_to_kilometers": meters_to_kilometers,
    "kilometers_to_meters": kilometers_to_meters,
    "meters_to_centimeters": meters_to_centimeters,
    "centimeters_to_meters": centimeters_to_meters,
    "meters_to_millimeters": meters_to_millimeters,
    "millimeters_to_meters": millimeters_to_meters,
    "meters_to_feet": meters_to_feet,
    "feet_to_meters": feet_to_meters,
    "meters_to_inches": meters_to_inches,
    "inches_to_meters": inches_to_meters,
    "meters_to_yards": meters_to_yards,
    "yards_to_meters": yards_to_meters,
    "meters_to_miles": meters_to_miles,
    "miles_to_meters": miles_to_meters,
    "meters_to_nautical_miles": meters_to_nautical_miles,
    "nautical_miles_to_meters": nautical_miles_to_meters,
    "kilometers_to_millimeters": kilometers_to_millimeters,
    "millimeters_to_kilometers": millimeters_to_kilometers,
    "kilograms_to_grams": kilograms_to_grams,
    "grams_to_kilograms": grams_to_kilograms,
    "kilograms_to_pounds": kilograms_to_pounds,
    "pounds_to_kilograms": pounds_to_kilograms,
    "kilograms_to_ounces": kilograms_to_ounces,
    "ounces_to_kilograms": ounces_to_kilograms,
    "kilograms_to_stones": kilograms_to_stones,
    "stones_to_kilograms": stones_to_kilograms,
    "kilograms_to_jin": kilograms_to_jin,
    "jin_to_kilograms": jin_to_kilograms,
    "grams_to_ounces": grams_to_ounces,
    "celsius_to_fahrenheit": celsius_to_fahrenheit,
    "fahrenheit_to_celsius": fahrenheit_to_celsius,
    "celsius_to_kelvin": celsius_to_kelvin,
    "kelvin_to_celsius": kelvin_to_celsius,
    "fahrenheit_to_kelvin": fahrenheit_to_kelvin,
    "kelvin_to_fahrenheit": kelvin_to_fahrenheit,
    "ounces_to_grams": ounces_to_grams,
    "liters_to_milliliters": liters_to_milliliters,
    "milliliters_to_liters": milliliters_to_liters,
    "liters_to_us_gallons": liters_to_us_gallons,
    "us_gallons_to_liters": us_gallons_to_liters,
    "liters_to_us_cups": liters_to_us_cups,
    "us_cups_to_liters": us_cups_to_liters,
    "liters_to_cubic_meters": liters_to_cubic_meters,
    "cubic_meters_to_liters": cubic_meters_to_liters,
    "milliliters_to_us_cups": milliliters_to_us_cups,
    "us_cups_to_milliliters": us_cups_to_milliliters,
    "square_meters_to_hectares": square_meters_to_hectares,
    "hectares_to_square_meters": hectares_to_square_meters,
    "square_meters_to_acres": square_meters_to_acres,
    "acres_to_square_meters": acres_to_square_meters,
    "square_meters_to_mu": square_meters_to_mu,
    "mu_to_square_meters": mu_to_square_meters,
    "square_meters_to_square_feet": square_meters_to_square_feet,
    "square_feet_to_square_meters": square_feet_to_square_meters,
    "hectares_to_mu": hectares_to_mu,
    "mu_to_hectares": mu_to_hectares,
    "mps_to_kmh": mps_to_kmh,
    "kmh_to_mps": kmh_to_mps,
    "mps_to_mph": mps_to_mph,
    "mph_to_mps": mph_to_mps,
    "mps_to_knots": mps_to_knots,
    "knots_to_mps": knots_to_mps,
    "kmh_to_knots": kmh_to_knots,
    "knots_to_kmh": knots_to_kmh,
}


def convert(name: str, value: float) -> float:
    """按名称调用换算函数，名称不存在时抛 KeyError。"""
    return CONVERSIONS[name](value)
