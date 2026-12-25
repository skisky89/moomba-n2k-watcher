package com.moomba.n2kwatcher.car

import com.moomba.n2kwatcher.data.PgnRecord
import com.moomba.n2kwatcher.data.TelemetryUiState
import com.moomba.n2kwatcher.data.UnitConverter
import com.moomba.n2kwatcher.data.UnitSystem
import java.util.Locale

data class FormattedRow(val title: String, val text: String)

object TelemetryFormatter {

    fun formatDepth(depthM: Double?, units: UnitSystem): String {
        if (depthM == null) return "--"
        return when (units) {
            UnitSystem.IMPERIAL -> String.format(Locale.US, "%.1f ft", UnitConverter.metersToFeet(depthM))
            UnitSystem.METRIC -> String.format(Locale.US, "%.2f m", depthM)
        }
    }

    fun formatSpeed(mps: Double?, units: UnitSystem): String {
        if (mps == null) return "--"
        return when (units) {
            UnitSystem.IMPERIAL -> String.format(Locale.US, "%.1f mph", UnitConverter.mpsToMph(mps))
            UnitSystem.METRIC -> String.format(Locale.US, "%.1f kt", UnitConverter.mpsToKnots(mps))
        }
    }

    fun formatTemp(tempC: Double?, units: UnitSystem): String {
        if (tempC == null) return "--"
        return when (units) {
            UnitSystem.IMPERIAL -> String.format(Locale.US, "%.1f°F", UnitConverter.celsiusToFahrenheit(tempC))
            UnitSystem.METRIC -> String.format(Locale.US, "%.1f°C", tempC)
        }
    }

    fun formatPressure(kpa: Int?, units: UnitSystem): String {
        if (kpa == null) return "--"
        return when (units) {
            UnitSystem.IMPERIAL -> String.format(Locale.US, "%.0f psi", UnitConverter.kpaToPsi(kpa.toDouble()))
            UnitSystem.METRIC -> "$kpa kPa"
        }
    }

    /** Strictly 4 rows for Android Auto PaneTemplate limits. */
    fun dashboardRows(state: TelemetryUiState): List<FormattedRow> {
        val s = state.snapshot
        val u = state.unitSystem
        val shallowPrefix = if (state.isShallowAlert) "SHALLOW! " else ""
        val staleSuffix = if (state.isStale) " [STALE]" else ""

        val row1 = FormattedRow(
            title = "${shallowPrefix}Depth ${formatDepth(s.depthM, u)}$staleSuffix",
            text = "Water ${formatTemp(s.waterTempC, u)} · Offset ${formatDepth(s.depthOffsetM, u)}"
        )
        val row2 = FormattedRow(
            title = "STW ${formatSpeed(s.stwMps, u)} · SOG ${formatSpeed(s.sogMps, u)}",
            text = "Heel ${fmtDeg(s.rollDeg)} · Pitch ${fmtDeg(s.pitchDeg)}"
        )
        val warnTag = if (s.engineWarnings != 0) " · WARN 0x${s.engineWarnings.toString(16)}" else ""
        val row3 = FormattedRow(
            title = "Engine ${s.rpm?.let { "$it RPM" } ?: "--"}$warnTag",
            text = "Temp ${formatTemp(s.engineTempC, u)} · Oil ${formatPressure(s.oilPressureKpa, u)} · ${s.batteryV?.let { String.format(Locale.US, "%.1fV", it) } ?: "--"}"
        )
        val row4 = FormattedRow(
            title = "Fuel ${s.fuelPct?.let { String.format(Locale.US, "%.0f%%", it) } ?: "--"} · Tabs P/S ${fmtPct(s.tabPortPct)}/${fmtPct(s.tabStbdPct)}",
            text = "Ballast P/S/C ${fmtPct(s.ballastPortPct)}/${fmtPct(s.ballastStbdPct)}/${fmtPct(s.ballastCenterPct)} · ${s.pgnCount} PGNs"
        )
        return listOf(row1, row2, row3, row4)
    }

    /** Strictly 4 rows for Android Auto EngineDetailScreen PaneTemplate. */
    fun engineRows(state: TelemetryUiState): List<FormattedRow> {
        val s = state.snapshot
        val u = state.unitSystem
        return listOf(
            FormattedRow(
                title = "RPM ${s.rpm?.let { "$it" } ?: "--"} · Hours ${s.engineHours?.let { String.format(Locale.US, "%.1f h", it) } ?: "--"}",
                text = "Indmar Raptor NMEA 2000 (127488 / 127489)"
            ),
            FormattedRow(
                title = "Coolant ${formatTemp(s.engineTempC, u)}",
                text = "Oil Pressure ${formatPressure(s.oilPressureKpa, u)}"
            ),
            FormattedRow(
                title = "Battery ${s.batteryV?.let { String.format(Locale.US, "%.2f V", it) } ?: "--"}",
                text = "Fuel Tank ${s.fuelPct?.let { String.format(Locale.US, "%.1f%%", it) } ?: "--"}"
            ),
            FormattedRow(
                title = "Surf Tabs P ${fmtPct(s.tabPortPct)} / S ${fmtPct(s.tabStbdPct)}",
                text = if (s.engineWarnings == 0) "Warnings: None (OK)" else "Warnings bitmask: 0x${s.engineWarnings.toString(16).uppercase(Locale.US)}"
            )
        )
    }

    fun formatPgnRow(record: PgnRecord): FormattedRow {
        val badge = if (record.known) "OK" else "UNK"
        val changedCount = record.diff.chunked(2).count { it == "01" }
        val diffNote = if (changedCount > 0) " · Δ$changedCount" else ""
        return FormattedRow(
            title = "PGN ${record.pgn} [$badge] src=${record.src}",
            text = String.format(Locale.US, "%.1f Hz · %s%s", record.hz, record.hex.ifEmpty { "--" }, diffNote)
        )
    }

    private fun fmtDeg(v: Double?): String = if (v == null) "--" else String.format(Locale.US, "%+.1f°", v)
    private fun fmtPct(v: Int?): String = if (v == null) "--" else "$v%"
}
