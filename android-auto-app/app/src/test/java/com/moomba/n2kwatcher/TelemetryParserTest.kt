package com.moomba.n2kwatcher

import com.moomba.n2kwatcher.data.ParsedMessage
import com.moomba.n2kwatcher.data.TelemetryParser
import com.moomba.n2kwatcher.data.TelemetryUiState
import com.moomba.n2kwatcher.data.UnitConverter
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TelemetryParserTest {

    @Test
    fun parseFullBleTelemetryPayload() {
        val json = """{"v":1,"ts":123456,"d":5.62,"do":0.30,"stw":5.01,"sog":5.10,"wt":23.4,"rol":6.2,"pit":5.8,"rpm":3250,"et":75.5,"op":358,"bv":13.9,"eh":245.3,"fl":78.0,"bp":100,"bs":85,"bc":100,"tp":0,"tsb":75,"engw":0,"pgns":14,"fps":42}"""
        val snap = TelemetryParser.parseTelemetryJson(json)
        assertNotNull(snap)
        snap!!
        assertEquals(1, snap.version)
        assertEquals(123456L, snap.timestampMs)
        assertEquals(5.62, snap.depthM!!, 0.001)
        assertEquals(5.01, snap.stwMps!!, 0.001)
        assertEquals(23.4, snap.waterTempC!!, 0.01)
        assertEquals(3250, snap.rpm)
        assertEquals(358, snap.oilPressureKpa)
        assertEquals(100, snap.ballastPortPct)
        assertEquals(85, snap.ballastStbdPct)
        assertEquals(100, snap.ballastCenterPct)
        assertEquals(0, snap.tabPortPct)
        assertEquals(75, snap.tabStbdPct)
        assertEquals(14, snap.pgnCount)
        assertEquals(42, snap.fps)
    }

    @Test
    fun parsePartialTelemetryOmitsMissingFields() {
        val snap = TelemetryParser.parseTelemetryJson("""{"v":1,"ts":500,"rpm":720,"pgns":2,"fps":10}""")
        assertNotNull(snap)
        assertEquals(720, snap!!.rpm)
        assertNull(snap.depthM)
        assertNull(snap.stwMps)
        assertNull(snap.oilPressureKpa)
    }

    @Test
    fun parseTcpEnvelopeTelemetryAndPgn() {
        val tMsg = TelemetryParser.parseEnvelopeLine(
            """{"type":"telemetry","data":{"v":1,"ts":999,"d":1.20,"pgns":5,"fps":12}}"""
        )
        assertTrue(tMsg is ParsedMessage.Telemetry)
        assertEquals(1.20, (tMsg as ParsedMessage.Telemetry).snapshot.depthM!!, 0.001)

        val pMsg = TelemetryParser.parseEnvelopeLine(
            """{"type":"pgn","data":{"pgn":130816,"src":42,"known":false,"hz":2.0,"hex":"9f99010203040506","diff":"0000010000000000"}}"""
        )
        assertTrue(pMsg is ParsedMessage.Pgn)
        val rec = (pMsg as ParsedMessage.Pgn).record
        assertEquals(130816, rec.pgn)
        assertEquals(42, rec.src)
        assertFalse(rec.known)
        assertEquals("0000010000000000", rec.diff)
    }

    @Test
    fun unitConversionsAndShallowAlert() {
        assertEquals(16.404, UnitConverter.metersToFeet(5.0), 0.01)
        assertEquals(11.185, UnitConverter.mpsToMph(5.0), 0.01)
        assertEquals(9.719, UnitConverter.mpsToKnots(5.0), 0.01)
        assertEquals(73.4, UnitConverter.celsiusToFahrenheit(23.0), 0.01)
        assertEquals(51.92, UnitConverter.kpaToPsi(358.0), 0.1)

        val shallow = TelemetryUiState(
            shallowThresholdFt = 5.0,
            snapshot = TelemetryParser.parseTelemetryJson("""{"v":1,"ts":1,"d":1.10}""")!!
        )
        assertTrue(shallow.isShallowAlert)

        val deep = shallow.copy(
            snapshot = TelemetryParser.parseTelemetryJson("""{"v":1,"ts":2,"d":4.50}""")!!
        )
        assertFalse(deep.isShallowAlert)
    }

    @Test
    fun parseJ1939TelemetryWithDtc() {
        val json = """{"v":1,"ts":123456,"bus":"j1939","rpm":3250,"et":75.0,"op":360,"bv":13.90,"eh":360.4,"fr":28.4,"eld":68,"trq":64,"thr":48.0,"spn":3051,"fmi":11,"engw":16,"pgns":9,"fps":18}"""
        val snap = TelemetryParser.parseTelemetryJson(json)
        assertNotNull(snap)
        snap!!
        assertEquals("j1939", snap.bus)
        assertEquals(28.4, snap.fuelRateLph!!, 0.01)
        assertEquals(68, snap.engineLoadPct)
        assertEquals(64, snap.torquePct)
        assertEquals(48.0, snap.throttlePct!!, 0.01)
        assertEquals(3051, snap.dtcSpn)
        assertEquals(11, snap.dtcFmi)
        assertEquals(7.5, UnitConverter.lphToGph(28.4), 0.1)
    }
}
