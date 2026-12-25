package com.moomba.n2kwatcher.data

import org.json.JSONObject

object BleProtocol {
    const val DEVICE_NAME = "MoombaN2K"
    const val SERVICE_UUID = "4d6f6f6d-6261-4e32-4b00-000000000001"
    const val CHAR_TELEMETRY_UUID = "4d6f6f6d-6261-4e32-4b00-000000000002"
    const val CHAR_PGN_SNIFF_UUID = "4d6f6f6d-6261-4e32-4b00-000000000003"
    const val CHAR_CONTROL_UUID = "4d6f6f6d-6261-4e32-4b00-000000000004"
    const val CCCD_UUID = "00002902-0000-1000-8000-00805f9b34fb"
    const val REQUESTED_MTU = 247
}

enum class UnitSystem {
    IMPERIAL,
    METRIC
}

enum class DataSourceType {
    BLE,
    TCP,
    DEMO
}

enum class ConnectionStatus {
    DISCONNECTED,
    CONNECTING,
    CONNECTED,
    STALE,
    ERROR
}

data class TelemetrySnapshot(
    val version: Int = 1,
    val timestampMs: Long = 0L,
    val depthM: Double? = null,
    val depthOffsetM: Double? = null,
    val stwMps: Double? = null,
    val sogMps: Double? = null,
    val waterTempC: Double? = null,
    val rollDeg: Double? = null,
    val pitchDeg: Double? = null,
    val rpm: Int? = null,
    val engineTempC: Double? = null,
    val oilPressureKpa: Int? = null,
    val batteryV: Double? = null,
    val engineHours: Double? = null,
    val fuelPct: Double? = null,
    val ballastPortPct: Int? = null,
    val ballastStbdPct: Int? = null,
    val ballastCenterPct: Int? = null,
    val tabPortPct: Int? = null,
    val tabStbdPct: Int? = null,
    val engineWarnings: Int = 0,
    val bus: String = "n2k",
    val fuelRateLph: Double? = null,
    val engineLoadPct: Int? = null,
    val torquePct: Int? = null,
    val throttlePct: Double? = null,
    val dtcSpn: Int? = null,
    val dtcFmi: Int? = null,
    val pgnCount: Int = 0,
    val fps: Int = 0
)

object IndmarSpnLookup {
    private val descriptions = mapOf(
        1324 to "Cyl 2 Catalyst Misfire",
        3050 to "Bank 1 Catalyst Inactive",
        3051 to "Bank 2 Catalyst Inactive",
        3256 to "Bank 1 O2 Sensor",
        3266 to "Bank 2 Post-Cat O2",
        4236 to "Bank 1 O2 Fuel Trim",
        4238 to "Bank 2 O2 Fuel Trim"
    )

    fun describe(spn: Int, fmi: Int): String {
        val label = descriptions[spn] ?: "SPN $spn"
        return "$label (SPN $spn FMI $fmi)"
    }
}

data class PgnRecord(
    val pgn: Int,
    val src: Int,
    val known: Boolean,
    val hz: Double,
    val hex: String,
    val diff: String,
    val lastSeenMs: Long = System.currentTimeMillis()
)

data class TelemetryUiState(
    val source: DataSourceType = DataSourceType.DEMO,
    val status: ConnectionStatus = ConnectionStatus.DISCONNECTED,
    val statusMessage: String = "Disconnected",
    val unitSystem: UnitSystem = UnitSystem.IMPERIAL,
    val shallowThresholdFt: Double = 5.0,
    val tcpHost: String = "127.0.0.1",
    val tcpPort: Int = 2000,
    val snapshot: TelemetrySnapshot = TelemetrySnapshot(),
    val pgnRecords: List<PgnRecord> = emptyList(),
    val lastUpdateMs: Long = 0L
) {
    val isShallowAlert: Boolean
        get() {
            val d = snapshot.depthM ?: return false
            return UnitConverter.metersToFeet(d) < shallowThresholdFt
        }

    val isStale: Boolean
        get() = status == ConnectionStatus.STALE
}

object UnitConverter {
    fun metersToFeet(m: Double): Double = m * 3.28084
    fun mpsToMph(mps: Double): Double = mps * 2.23694
    fun mpsToKnots(mps: Double): Double = mps * 1.94384
    fun celsiusToFahrenheit(c: Double): Double = c * 9.0 / 5.0 + 32.0
    fun kpaToPsi(kpa: Double): Double = kpa * 0.145038
    fun lphToGph(lph: Double): Double = lph * 0.264172
}

sealed class ParsedMessage {
    data class Telemetry(val snapshot: TelemetrySnapshot) : ParsedMessage()
    data class Pgn(val record: PgnRecord) : ParsedMessage()
}

object TelemetryParser {

    fun parseEnvelopeLine(line: String, nowMs: Long = System.currentTimeMillis()): ParsedMessage? {
        val trimmed = line.trim()
        if (trimmed.isEmpty()) return null
        return try {
            val obj = JSONObject(trimmed)
            when (obj.optString("type", "")) {
                "telemetry" -> obj.optJSONObject("data")?.let { ParsedMessage.Telemetry(fromTelemetryJson(it)) }
                "pgn" -> obj.optJSONObject("data")?.let { ParsedMessage.Pgn(fromPgnJson(it, nowMs)) }
                else -> {
                    // Fallback: raw BLE telemetry payload without envelope
                    if (obj.has("v") && obj.has("ts")) {
                        ParsedMessage.Telemetry(fromTelemetryJson(obj))
                    } else if (obj.has("pgn") && obj.has("hex")) {
                        ParsedMessage.Pgn(fromPgnJson(obj, nowMs))
                    } else {
                        null
                    }
                }
            }
        } catch (_: Exception) {
            null
        }
    }

    fun parseTelemetryJson(json: String): TelemetrySnapshot? {
        return try {
            fromTelemetryJson(JSONObject(json))
        } catch (_: Exception) {
            null
        }
    }

    fun parsePgnJson(json: String, nowMs: Long = System.currentTimeMillis()): PgnRecord? {
        return try {
            fromPgnJson(JSONObject(json), nowMs)
        } catch (_: Exception) {
            null
        }
    }

    private fun fromTelemetryJson(obj: JSONObject): TelemetrySnapshot = TelemetrySnapshot(
        version = obj.optInt("v", 1),
        timestampMs = obj.optLong("ts", 0L),
        depthM = obj.optNullableDouble("d"),
        depthOffsetM = obj.optNullableDouble("do"),
        stwMps = obj.optNullableDouble("stw"),
        sogMps = obj.optNullableDouble("sog"),
        waterTempC = obj.optNullableDouble("wt"),
        rollDeg = obj.optNullableDouble("rol"),
        pitchDeg = obj.optNullableDouble("pit"),
        rpm = obj.optNullableInt("rpm"),
        engineTempC = obj.optNullableDouble("et"),
        oilPressureKpa = obj.optNullableInt("op"),
        batteryV = obj.optNullableDouble("bv"),
        engineHours = obj.optNullableDouble("eh"),
        fuelPct = obj.optNullableDouble("fl"),
        ballastPortPct = obj.optNullableInt("bp"),
        ballastStbdPct = obj.optNullableInt("bs"),
        ballastCenterPct = obj.optNullableInt("bc"),
        tabPortPct = obj.optNullableInt("tp"),
        tabStbdPct = obj.optNullableInt("tsb"),
        engineWarnings = obj.optInt("engw", 0),
        bus = obj.optString("bus", "n2k"),
        fuelRateLph = obj.optNullableDouble("fr"),
        engineLoadPct = obj.optNullableInt("eld"),
        torquePct = obj.optNullableInt("trq"),
        throttlePct = obj.optNullableDouble("thr"),
        dtcSpn = obj.optNullableInt("spn"),
        dtcFmi = obj.optNullableInt("fmi"),
        pgnCount = obj.optInt("pgns", 0),
        fps = obj.optInt("fps", 0)
    )

    private fun fromPgnJson(obj: JSONObject, nowMs: Long): PgnRecord = PgnRecord(
        pgn = obj.getInt("pgn"),
        src = obj.optInt("src", 0),
        known = obj.optBoolean("known", false),
        hz = obj.optDouble("hz", 0.0),
        hex = obj.optString("hex", ""),
        diff = obj.optString("diff", ""),
        lastSeenMs = nowMs
    )

    private fun JSONObject.optNullableDouble(key: String): Double? {
        if (!has(key) || isNull(key)) return null
        val v = optDouble(key, Double.NaN)
        return if (v.isNaN()) null else v
    }

    private fun JSONObject.optNullableInt(key: String): Int? {
        if (!has(key) || isNull(key)) return null
        return optInt(key)
    }
}
