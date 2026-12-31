"""Write tests/fixtures/: synthetic files in the formats PlotLab reads.

Every value is invented (a simple formula plus seeded noise); nothing is read from
``data/`` or from any other source. Only the layout follows the real instrument
files: encoding, delimiter, header block, column names, units row, empty columns, line
endings. The result is the same on every run. Run from the project folder:

    python tests/make_fixtures.py [output folder]
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import pandas as pd

FIXTURES = Path(__file__).resolve().parent / "fixtures"
N_ROWS = 50
CRLF = "\r\n"

# ---------------------------------------------------------------- PPMS VSM (.dat)

_PPMS_START = (
    "Comment,Time Stamp (sec),Temperature (K),Magnetic Field (Oe),Moment (emu),"
    "M. Std. Err. (emu),Transport Action,Averaging Time (sec),Frequency (Hz),"
    "Peak Amplitude (mm),Center Position (mm),Coil Signal' (mV),Coil Signal\" (mV),"
    "Range (mV),M. Quad. Signal (emu),M. Raw' (emu),M. Raw\" (emu),Min. Temperature (K),"
    "Max. Temperature (K),Min. Field (Oe),Max. Field (Oe),Mass (grams),Motor Lag (deg),"
    "Pressure (Torr),VSM Status (code),Motor Status (code),Measure Status (code),"
    "Measure Count,"
).split(",")[:-1]
_PPMS_END = (
    "System Field (Oe),Sample Position (deg),"
    + "".join(f"Bridge {i} Resistance (ohms),Bridge {i} Excitation (µA)," for i in range(1, 5))
    + "Signal 1 Vin (V),Signal 2 Vin (V),Digital Inputs (code),Drive 1 Iout (mA),"
    "Drive 1 Ipower (W),Drive 2 Iout (mA),Drive 2 Ipower (W),Pressure (),"
    + ",".join(f"Map {i} ()" for i in range(20, 30))
).split(",")
PPMS_SHORT = [*_PPMS_START, "PPMS Status (code)", "System Temp. (K)", *_PPMS_END]
PPMS_LONG = [
    *_PPMS_START,
    "System Temp. (K)",
    "Temp. Status (code)",
    "Field Status (code)",
    "Chamber Status (code)",
    "Position Status (code)",
    "Evercool Status (code)",
    "Motor Current (amps)",
    "Motor Heatsink Temp. (C)",
    *_PPMS_END,
]

# The [Header] block: 30 lines up to and including [Data], every entry a placeholder.
PPMS_HEADER = """\
[Header]
; VSM Data File (default extension .dat)
; Synthetic example written by tests/make_fixtures.py
TITLE,
FILEOPENTIME,3900000000.000,01/01/2020,9:00 am
BYAPP,VSM,1.0,1.0
INFO,Example VSM Option,APPNAME
INFO,Example Motor Controller,MOTOR_MODULE_NAME
INFO,0000-000,MOTOR_HW_VERSION
INFO,000,MOTOR_SERIAL_NUMBER
INFO,Example 1.0,MOTOR_SOFTWARE_VERSION
INFO,Example Detection Module,VSM_MODULE_NAME
INFO,0000-000,VSM_HW_VERSION
INFO,000,VSM_SERIAL_NUMBER
INFO,Example 1.0,VSM_SOFTWARE_VERSION
INFO,000,PREAMP_SERIAL_NUMBER
INFO,000,COIL_SERIAL_NUMBER
INFO,0,MOMENT_UNITS
INFO,Example material,SAMPLE_MATERIAL
INFO,Synthetic data,SAMPLE_COMMENT
INFO,50.000,SAMPLE_MASS
INFO,,SAMPLE_VOLUME
INFO,,SAMPLE_MOLECULAR_WEIGHT
INFO,,SAMPLE_SIZE
INFO,,SAMPLE_SHAPE
DATATYPE,COMMENT,1
DATATYPE,TIME,2
STARTUPAXIS,X,2
STARTUPAXIS,Y1,5
[Data]""".split("\n")


def _sweep(start: float, stop: float, centre: float, n: int) -> np.ndarray:
    """n fields from start to stop, closer together around ``centre`` (the switching)."""
    grid = np.linspace(start, stop, 4001)
    weight = 1 + 7 * np.exp(-(((grid - centre) / 7000) ** 2))
    way = np.cumsum(weight)
    return np.interp(np.linspace(way[0], way[-1], n), way, grid)


def _loop(n: int, ms: float, hc: float, width: float) -> tuple[np.ndarray, np.ndarray]:
    """Field and moment: initial curve to +40 kOe, down to -40 kOe, up again."""
    n_down = n_up = (n - 8) // 2
    first = np.linspace(0, 40000, n - n_down - n_up + 1)[:-1]
    down = _sweep(40000, -40000, -hc, n_down)
    up = _sweep(-40000, 40000, hc, n_up + 1)[1:]
    up = np.append(up, 40000.0)[:n_up]
    slope = ms / 500000
    m_first = ms * np.tanh(first / (1.5 * hc))
    m = (
        np.r_[m_first, ms * np.tanh((down + hc) / width), ms * np.tanh((up - hc) / width)]
        + slope * np.r_[first, down, up]
    )
    return np.r_[first, down, up], m


def _ppms_rows(
    columns: list[str],
    seed: int,
    *,
    t0: float,
    temperature: float,
    ms: float,
    hc: float,
    width: float,
    lead_row: bool,
) -> list[str]:
    """The data rows; ``lead_row``: the first one has only time, field and status."""
    rng = np.random.default_rng(seed)
    n = N_ROWS - lead_row
    field, moment = _loop(n, ms, hc, width)
    field = field + rng.normal(0, 2, n)
    moment = moment + rng.normal(0, 0.002 * ms, n)
    time = t0 + np.cumsum(rng.uniform(1.0, 2.0, n))
    temp = temperature + 0.02 * np.sin(np.arange(n) / 8) + rng.normal(0, 0.002, n)
    rows = []

    def add(values: dict[str, str]) -> None:
        assert set(values) <= {*PPMS_SHORT, *PPMS_LONG}
        rows.append(",".join(values.get(c, "") for c in columns))

    status = {
        "Temp. Status (code)": "1",
        "Field Status (code)": "1",
        "Chamber Status (code)": "1",
        "Position Status (code)": "1",
        "Evercool Status (code)": "0",
    }
    if lead_row:
        add(
            {
                "Time Stamp (sec)": f"{t0:.3f}",
                "Magnetic Field (Oe)": "0.25",
                "Transport Action": "2",
                "Center Position (mm)": "12.5",
                "Min. Field (Oe)": "0.25",
                "Max. Field (Oe)": "0.25",
                "Pressure (Torr)": "8.5",
                "System Temp. (K)": f"{temperature:.4f}",
                "System Field (Oe)": "0.25",
                "Motor Current (amps)": "0.05",
                "Motor Heatsink Temp. (C)": "40.0",
                "Map 25 ()": f"{temperature:.4f}",
                **status,
            }
        )
    for i in range(n):
        h, m, t = field[i], moment[i], temp[i]
        add(
            {
                "Comment": "sample offset = 35.00 mm touchdown = 6.00 mm" if i == 0 else "",
                "Time Stamp (sec)": f"{time[i]:.3f}",
                "Temperature (K)": f"{t:.5f}",
                "Magnetic Field (Oe)": f"{h:.4f}",
                "Moment (emu)": f"{m:.8f}",
                "M. Std. Err. (emu)": f"{rng.uniform(0.001, 0.003) * ms:.4E}",
                "Transport Action": "1",
                "Averaging Time (sec)": "1.0",
                "Frequency (Hz)": "40.0",
                "Peak Amplitude (mm)": f"{2 + rng.normal(0, 1e-4):.6f}",
                "Center Position (mm)": "12.5",
                "Coil Signal' (mV)": f"{10 * m:.6f}",
                'Coil Signal" (mV)': f"{2 * m:.6f}",
                "Range (mV)": "250",
                "M. Quad. Signal (emu)": f"{0.004 * m:.8f}",
                "M. Raw' (emu)": f"{0.9999 * m:.8f}",
                'M. Raw" (emu)': f"{0.005 * m:.8f}",
                "Min. Temperature (K)": f"{t - 0.0005:.5f}",
                "Max. Temperature (K)": f"{t + 0.0005:.5f}",
                "Min. Field (Oe)": f"{h - 50:.4f}",
                "Max. Field (Oe)": f"{h + 50:.4f}",
                "Mass (grams)": f"{50 + rng.normal(0, 0.1):.5f}",
                "Motor Lag (deg)": f"{20 + rng.normal(0, 0.01):.5f}",
                "Pressure (Torr)": f"{8.5 + 0.5 * rng.integers(-1, 2):.1f}",
                "VSM Status (code)": "0",
                "Motor Status (code)": "0",
                "Measure Status (code)": "0",
                "Measure Count": "40",
                "PPMS Status (code)": "4000",
                "System Temp. (K)": f"{t - 0.1:.4f}",
                "Motor Current (amps)": f"{2 + rng.normal(0, 0.01):.5f}",
                "Motor Heatsink Temp. (C)": f"{40 + 0.2 * i:.1f}",
                "System Field (Oe)": f"{h:.4f}",
                "Drive 1 Iout (mA)": "0",
                "Pressure ()": f"{15 + rng.normal(0, 0.2):.4f}",
                "Map 25 ()": f"{t:.5f}",
                **status,
            }
        )
    return rows


def ppms_loop(path: Path) -> None:
    """The header line comes first; ISO-8859-1."""
    rows = _ppms_rows(
        PPMS_SHORT, 1, t0=15500000, temperature=300, ms=6, hc=9000, width=5000, lead_row=False
    )
    _text(path, [",".join(PPMS_SHORT), *rows], CRLF, "iso-8859-1")


def ppms_loop_header(path: Path) -> None:
    """A [Header] ... [Data] block before the column names; ISO-8859-1."""
    rows = _ppms_rows(
        PPMS_LONG, 2, t0=3900000000, temperature=300, ms=10, hc=15000, width=6000, lead_row=True
    )
    _text(path, [*PPMS_HEADER, ",".join(PPMS_LONG), *rows], CRLF, "iso-8859-1")


def ppms_loop_blank_line(path: Path) -> None:
    """A blank first line and no micro sign, so valid UTF-8."""
    rows = _ppms_rows(
        PPMS_LONG, 3, t0=3900050000, temperature=290, ms=14, hc=5000, width=4000, lead_row=True
    )
    _text(path, ["", ",".join(PPMS_LONG).replace("µ", " "), *rows], CRLF)


# ---------------------------------------------------------------- SPS process log (.csv)

SPS_NAMES = (
    "Nr.;Datum;Zeit;P.Zeit;AV Pyro top;AV Control TC;AV Piston TC Top;AV Piston TC Bot;"
    "AV Transformer T;SV Temperature  ;AV CZ Output;AV abs. pressure;Vacuum;"
    "AV rel. pressure;SV Rel. Pressure;SV Force        ;AV Force;AV Abs. Piston T;"
    "AV Rel. Piston T;AV Speed;Power;U RMS;I RMS"
)
SPS_UNITS = ";;;;°C;°C;°C;°C;°C;°C    ;%;mbar(a;mbar(a;mbar(g;mbar(g;kN    ;kN;mm;mm;mm/min;kW;V;kA"


def _comma(value: float, digits: int) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _comma_exp(value: float) -> str:
    """1000 -> 1,00E3 and 0.05 -> 5,00E-2, as the machine writes it."""
    mantissa, exponent = f"{value:.2E}".split("E")
    return f"{mantissa.replace('.', ',')}E{int(exponent)}"


def _sps_log(seed: int, start: str, heating: float, force: float) -> Callable[[Path], None]:
    def write(path: Path) -> None:
        rng = np.random.default_rng(seed)
        clock = pd.Timestamp(start)
        rows = []
        for i in range(N_ROWS):
            now = clock + pd.Timedelta(seconds=i)
            hot = max(0, i - 25)  # the set point is held, then ramped
            pressure = 1000 * np.exp(-i / 25)
            sv = 20 + heating * hot
            av = 20 + heating * max(0, hot - 2) + rng.normal(0, 0.3)
            power = 0.05 * hot + abs(rng.normal(0, 0.02))
            load = 3 + (force - 3) * i / (N_ROWS - 1)
            cells = [
                str(i + 1),
                f"{now:%d.%m.%Y}",
                f"{now:%H:%M:%S}",
                f"00:00:{i:02d}",
                _comma(max(250.0, av), 1),  # the pyrometer reads 250 at least
                _comma(av, 1),
                _comma(20 + 0.10 * hot, 1),
                _comma(19 + 0.08 * hot, 1),
                _comma(22 + 0.02 * i, 1),
                _comma(sv, 1),
                _comma(min(100.0, 2.0 * hot), 1),
                _comma(pressure, 1),
                _comma_exp(pressure),
                _comma(pressure - 1000, 1),
                "20,00",
                _comma(load, 1),
                _comma(load + rng.normal(0, 0.05), 1),
                _comma(40 + 0.004 * i, 2),
                _comma(0.004 * i, 2),
                _comma(rng.normal(0.02, 0.02), 3),
                _comma(power, 1),
                _comma(0.1 * hot, 2),
                _comma(0.05 + 0.02 * hot, 3),
            ]
            rows.append(";".join(cells))
        _text(path, [SPS_NAMES, SPS_UNITS, *rows], CRLF, "iso-8859-1")

    return write


# ---------------------------------------------------------------- other text files


def _peak(x: np.ndarray, centre: float, width: float) -> np.ndarray:
    return np.exp(-(((x - centre) / width) ** 2) / 2)


def xrd_pattern(path: Path) -> None:
    """Two whitespace-separated columns without a header."""
    rng = np.random.default_rng(6)
    x = 5 + 0.02 * np.arange(N_ROWS)
    y = np.round(800 + 400 * _peak(x, 5.4, 0.08) + rng.normal(0, 15, N_ROWS))
    _text(path, [f"{a:.5f} {b:.3f}" for a, b in zip(x, y, strict=True)], CRLF)


def xrd_stepscan(path: Path) -> None:
    """Five header lines (start, step, end in the last one), then ten counts per line."""
    rng = np.random.default_rng(7)
    x = 10 + 0.1 * np.arange(N_ROWS * 10)
    rate = 150 + 900 * _peak(x, 25, 0.4) + 500 * _peak(x, 36, 0.4) + 300 * _peak(x, 48, 0.5)
    counts = np.round(rate + np.sqrt(rate) * rng.normal(size=x.size)).astype(int)
    header = [
        "SampleIdent ____ DataFileName ______",
        "DiffrType ______   GeneratorVoltage __   TubeCurrent __",
        "Anode __    Alpha1  1.00000    Alpha2  1.00000    Ratio  0.00000",
        "MonochromatorUsed __   DivergenceSlit _      ReceivingSlit ___ ",
        f"{x[0]:8.3f}{0.1:8.3f}{x[-1]:8.3f}    MeasureDateTime 01/01/2020   12:00",
    ]
    rows = ["".join(f"{c:8d}" for c in row) for row in counts.reshape(-1, 10)]
    _text(path, [*header, *rows, ""], CRLF)


def two_columns_tab(path: Path) -> None:
    rng = np.random.default_rng(8)
    t = 100 + 2.0 * np.arange(19)
    m = 0.02 * np.tanh((130 - t) / 10) + rng.normal(0, 0.0005, t.size)
    _text(path, [f"{a:.3f}\t{b:.3f}" for a, b in zip(t, m, strict=True)], CRLF)


def monthly_counts(path: Path) -> None:
    """Months as YYYY-MM; the name of the second column starts with '#'."""
    rng = np.random.default_rng(9)
    i = np.arange(N_ROWS)
    counts = 240 + 3 * i + 30 * np.sin(2 * np.pi * i / 12) + rng.normal(0, 4, N_ROWS)
    months = pd.period_range("2001-01", periods=N_ROWS, freq="M")
    rows = [f"{m},{round(c)}" for m, c in zip(months, counts, strict=True)]
    _text(path, ["Month,#Count", *rows])


def daily_scores(path: Path) -> None:
    """ISO time stamps, a number and a text column."""
    rng = np.random.default_rng(10)
    days = pd.date_range("2020-01-01", periods=N_ROWS, freq="D")
    rows = []
    for i, day in enumerate(days):
        phase, level = ("Phase A", 20) if i < 30 else ("Phase B", 5)
        rows.append(f"{day:%Y-%m-%dT%H:%M:%S}.000,{level + rng.uniform(0, 10):.2f},{phase}")
    _text(path, ["Date,Score,Phase", *rows])


# ---------------------------------------------------------------- Parquet


def hourly_prices(path: Path) -> None:
    """Start and end times as ordinary columns (plain row numbers as index)."""
    rng = np.random.default_rng(11)
    start = pd.date_range("2020-01-01", periods=N_ROWS, freq="h").astype("datetime64[ns]")
    hour = start.hour.to_numpy()
    price = np.round(100 + 30 * np.sin(2 * np.pi * (hour - 6) / 24) + rng.normal(0, 5, N_ROWS), 2)
    pd.DataFrame(
        {
            "start_utc": start,
            "end_utc": start + pd.Timedelta(hours=1),
            "price_ct_kwh": np.round(price / 10, 2),
            "price_eur_mwh": price,
            "hour": hour.astype("int64"),
            "date": start.date,
        }
    ).to_parquet(path)


def daily_prices(path: Path) -> None:
    """One value column; the time (UTC) is the index."""
    rng = np.random.default_rng(12)
    days = pd.date_range("2020-01-01", periods=N_ROWS, freq="D", tz="UTC", name="datetime_utc")
    weekend = np.where(days.day_of_week >= 5, -8.0, 0.0)
    price = 50 + weekend + 0.1 * np.arange(N_ROWS) + rng.normal(0, 2, N_ROWS)
    index = pd.DatetimeIndex(days.astype("datetime64[us, UTC]"), freq=None)
    pd.DataFrame({"price_eur_mwh": np.round(price, 3)}, index=index).to_parquet(path)


def daily_weather(path: Path) -> None:
    """Many number columns: five quantities at three invented stations."""
    rng = np.random.default_rng(13)
    days = pd.date_range("2020-01-01", periods=N_ROWS, freq="D").astype("datetime64[ns]")
    columns: dict[str, object] = {"datetime_utc": days, "date": days.strftime("%Y-%m-%d")}
    season = np.sin(2 * np.pi * np.arange(N_ROWS) / 25)
    for k, station in enumerate(("station_a", "station_b", "station_c")):
        cloud = rng.integers(0, 101, N_ROWS)
        columns[f"wind_{station}"] = np.round(10 + 3 * k + rng.uniform(-4, 4, N_ROWS), 1)
        columns[f"cloud_{station}"] = cloud
        columns[f"temp_{station}"] = np.round(5 + 2 * k + 4 * season + rng.normal(0, 1, N_ROWS), 1)
        columns[f"solar_{station}"] = np.round(0.5 * (1 - cloud / 120), 3)
        columns[f"sunshine_{station}"] = np.round(8 * (1 - cloud / 100), 1)
    pd.DataFrame(columns).to_parquet(path)


# ---------------------------------------------------------------- all files


def _text(path: Path, lines: Sequence[str], newline: str = "\n", encoding: str = "utf-8") -> None:
    path.write_bytes((newline.join(lines) + newline).encode(encoding))


def _lines(*lines: str) -> Callable[[Path], None]:
    return lambda path: _text(path, lines)


FILES: dict[str, Callable[[Path], None]] = {
    "ppms_loop.dat": ppms_loop,
    "ppms_loop_header.dat": ppms_loop_header,
    "ppms_loop_blank_line.dat": ppms_loop_blank_line,
    "sps_log.csv": _sps_log(4, "2020-01-01 09:00:00", heating=15, force=5),
    "sps_log_2.CSV": _sps_log(5, "2020-01-02 14:30:00", heating=12, force=8),
    "xrd_pattern.xy": xrd_pattern,
    "xrd_stepscan.dat": xrd_stepscan,
    "two_columns_tab.dat": two_columns_tab,
    "monthly_counts.csv": monthly_counts,
    "daily_scores.csv": daily_scores,
    "hourly_prices.parquet": hourly_prices,
    "daily_prices.parquet": daily_prices,
    "daily_weather.parquet": daily_weather,
    "comments_footer.txt": _lines(
        "# example instrument",
        "# operator: nobody",
        "T\tR",
        "1.5\t10.0",
        "2.5\t11.0",
        "# pause",
        "3.5\t12.0",
        "4.5\t13.0",
        "5.5\t14.0",
        "END OF FILE",
    ),
    "whitespace_decimal_comma.txt": _lines(
        "1,5 2,25", "2,5 3,5", "3,5 4,75", "4,5 6,0", "5,5 7,25"
    ),
    "broken_empty.dat": lambda path: path.write_bytes(b""),
    "broken_binary.dat": lambda path: path.write_bytes(b"\x00\x01\x02\x03 not a text file"),
    "broken_no_numbers.txt": _lines("Example notes", "only words", "no numbers here at all"),
    "broken_not_parquet.parquet": _lines("this is not parquet"),
}


def main(folder: Path = FIXTURES) -> None:
    folder.mkdir(exist_ok=True)
    for name, write in FILES.items():
        write(folder / name)
        print(folder / name)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:2]))
