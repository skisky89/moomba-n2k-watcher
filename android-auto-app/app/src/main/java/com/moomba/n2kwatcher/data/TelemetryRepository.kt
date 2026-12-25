package com.moomba.n2kwatcher.data

import android.content.Context
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

object TelemetryRepository : TelemetryListener {
    private const val STALE_TIMEOUT_MS = 4000L
    private const val MAX_PGN_RECORDS = 64

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val _state = MutableStateFlow(TelemetryUiState())
    val state: StateFlow<TelemetryUiState> = _state.asStateFlow()

    private val pgnMap = LinkedHashMap<String, PgnRecord>()
    private var appContext: Context? = null
    private var activeSource: TelemetrySource? = null
    private var watchdogStarted = false

    fun init(context: Context) {
        appContext = context.applicationContext
        if (!watchdogStarted) {
            watchdogStarted = true
            scope.launch {
                while (true) {
                    delay(1000L)
                    val cur = _state.value
                    if (cur.status == ConnectionStatus.CONNECTED &&
                        cur.lastUpdateMs > 0L &&
                        System.currentTimeMillis() - cur.lastUpdateMs > STALE_TIMEOUT_MS
                    ) {
                        _state.update {
                            it.copy(status = ConnectionStatus.STALE, statusMessage = "Signal stale (>4s)")
                        }
                    }
                }
            }
        }
    }

    @Synchronized
    fun selectSource(sourceType: DataSourceType) {
        activeSource?.stop()
        activeSource = null
        synchronized(pgnMap) { pgnMap.clear() }

        val cur = _state.value
        _state.value = cur.copy(
            source = sourceType,
            status = ConnectionStatus.DISCONNECTED,
            statusMessage = "Starting $sourceType...",
            pgnRecords = emptyList(),
            lastUpdateMs = 0L
        )

        val ctx = appContext
        val source: TelemetrySource = when (sourceType) {
            DataSourceType.DEMO -> DemoTelemetrySource(this)
            DataSourceType.TCP -> TcpTelemetrySource(cur.tcpHost, cur.tcpPort, this)
            DataSourceType.BLE -> {
                if (ctx == null) {
                    onStatus(ConnectionStatus.ERROR, "App context unavailable")
                    return
                }
                BleTelemetrySource(ctx, this)
            }
        }
        activeSource = source
        source.start()
    }

    fun updateTcpEndpoint(host: String, port: Int) {
        _state.update { it.copy(tcpHost = host.trim().ifEmpty { "127.0.0.1" }, tcpPort = port.coerceIn(1, 65535)) }
    }

    fun toggleUnits() {
        _state.update {
            it.copy(
                unitSystem = if (it.unitSystem == UnitSystem.IMPERIAL) UnitSystem.METRIC else UnitSystem.IMPERIAL
            )
        }
    }

    fun setShallowThresholdFt(ft: Double) {
        _state.update { it.copy(shallowThresholdFt = ft.coerceIn(1.0, 20.0)) }
    }

    fun sendControlCommand(cmd: String) {
        activeSource?.sendCommand(cmd)
    }

    override fun onStatus(status: ConnectionStatus, message: String) {
        _state.update { it.copy(status = status, statusMessage = message) }
    }

    override fun onTelemetry(snapshot: TelemetrySnapshot) {
        val now = System.currentTimeMillis()
        _state.update {
            val status = if (it.status == ConnectionStatus.STALE || it.status == ConnectionStatus.CONNECTING) {
                ConnectionStatus.CONNECTED
            } else {
                it.status
            }
            it.copy(snapshot = snapshot, lastUpdateMs = now, status = status)
        }
    }

    override fun onPgn(record: PgnRecord) {
        val key = "${record.src}:${record.pgn}"
        val sorted: List<PgnRecord>
        synchronized(pgnMap) {
            pgnMap[key] = record
            if (pgnMap.size > MAX_PGN_RECORDS) {
                val oldestKey = pgnMap.entries.minByOrNull { it.value.lastSeenMs }?.key
                if (oldestKey != null) pgnMap.remove(oldestKey)
            }
            sorted = pgnMap.values.sortedWith(compareBy<PgnRecord>({ it.known }, { it.pgn }, { it.src }))
        }
        _state.update { it.copy(pgnRecords = sorted) }
    }
}
