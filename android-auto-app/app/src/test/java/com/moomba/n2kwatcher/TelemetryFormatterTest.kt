package com.moomba.n2kwatcher

import com.moomba.n2kwatcher.car.TelemetryFormatter
import com.moomba.n2kwatcher.data.ConnectionStatus
import com.moomba.n2kwatcher.data.PgnRecord
import com.moomba.n2kwatcher.data.TelemetrySnapshot
import com.moomba.n2kwatcher.data.TelemetryUiState
import com.moomba.n2kwatcher.data.UnitSystem
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class TelemetryFormatterTest {

    private val sampleSnapshot = TelemetrySnapshot(
        depthM = 5.62,
        depthOffsetM = 0.30,
        stwMps = 5.01,
        sogMps = 5.10,
        waterTempC = 23.4,
        rollDeg = 6.2,
        pitchDeg = 5.8,
        rpm = 3250,
        engineTempC = 75.5,
        oilPressureKpa = 358,
        batteryV = 13.9,
        engineHours = 245.3,
        fuelPct = 78.0,
        ballastPortPct = 100,
        ballastStbdPct = 85,
        ballastCenterPct = 100,
        tabPortPct = 0,
        tabStbdPct = 75,
        engineWarnings = 0,
        pgnCount = 14,
        fps = 42
    )

    @Test
    fun dashboardRowsRespectFourRowLimitAndFormatImperial() {
        val state = TelemetryUiState(
            unitSystem = UnitSystem.IMPERIAL,
            status = ConnectionStatus.CONNECTED,
            snapshot = sampleSnapshot
        )
        val rows = TelemetryFormatter.dashboardRows(state)
        assertEquals(4, rows.size)
        assertTrue(rows[0].title.contains("18.4 ft"))
        assertTrue(rows[0].text.contains("74.1°F"))
        assertTrue(rows[1].title.contains("11.2 mph"))
        assertTrue(rows[2].title.contains("3250 RPM"))
        assertTrue(rows[3].text.contains("100%/85%/100%"))
    }

    @Test
    fun dashboardRowsHighlightShallowAlertAndMetric() {
        val state = TelemetryUiState(
            unitSystem = UnitSystem.METRIC,
            status = ConnectionStatus.STALE,
            shallowThresholdFt = 5.0,
            snapshot = sampleSnapshot.copy(depthM = 1.05, engineWarnings = 0x04)
        )
        val rows = TelemetryFormatter.dashboardRows(state)
        assertEquals(4, rows.size)
        assertTrue(rows[0].title.startsWith("SHALLOW!"))
        assertTrue(rows[0].title.contains("1.05 m"))
        assertTrue(rows[0].title.contains("[STALE]"))
        assertTrue(rows[2].title.contains("WARN 0x4"))
    }

    @Test
    fun engineRowsAndPgnRowFormatting() {
        val state = TelemetryUiState(snapshot = sampleSnapshot)
        val engRows = TelemetryFormatter.engineRows(state)
        assertEquals(4, engRows.size)
        assertTrue(engRows[0].title.contains("3250"))
        assertTrue(engRows[3].text.contains("None (OK)"))

        val rec = PgnRecord(
            pgn = 130816,
            src = 42,
            known = false,
            hz = 2.0,
            hex = "9f99010203040506",
            diff = "0000010001000000"
        )
        val row = TelemetryFormatter.formatPgnRow(rec)
        assertTrue(row.title.contains("[UNK]"))
        assertTrue(row.text.contains("Δ2"))
    }

    @Test
    fun j1939DashboardAndDtcFormatting() {
        val jState = TelemetryUiState(
            unitSystem = UnitSystem.IMPERIAL,
            snapshot = sampleSnapshot.copy(
                bus = "j1939",
                fuelRateLph = 28.4,
                engineLoadPct = 68,
                torquePct = 64,
                throttlePct = 48.0,
                dtcSpn = 3051,
                dtcFmi = 11,
                engineWarnings = 0x10
            )
        )
        val dash = TelemetryFormatter.dashboardRows(jState)
        assertEquals(4, dash.size)
        assertTrue(dash[2].title.contains("SPN 3051/11"))
        assertTrue(dash[3].title.contains("7.5 gph"))

        val eng = TelemetryFormatter.engineRows(jState)
        assertEquals(4, eng.size)
        assertTrue(eng[0].text.contains("SAE J1939"))
        assertTrue(eng[3].text.contains("Bank 2 Catalyst Inactive"))
    }
}
