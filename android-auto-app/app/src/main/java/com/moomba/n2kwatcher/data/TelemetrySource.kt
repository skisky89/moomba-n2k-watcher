package com.moomba.n2kwatcher.data

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import android.os.ParcelUuid
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.InetSocketAddress
import java.net.Socket
import java.util.UUID
import kotlin.math.cos
import kotlin.math.sin

interface TelemetrySource {
    fun start()
    fun stop()
    fun sendCommand(cmd: String) {}
}

interface TelemetryListener {
    fun onStatus(status: ConnectionStatus, message: String)
    fun onTelemetry(snapshot: TelemetrySnapshot)
    fun onPgn(record: PgnRecord)
}

class DemoTelemetrySource(
    private val listener: TelemetryListener
) : TelemetrySource {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private var job: Job? = null

    override fun start() {
        stop()
        listener.onStatus(ConnectionStatus.CONNECTED, "Built-in Demo (2019 Moomba Craz)")
        job = scope.launch {
            val startMs = System.currentTimeMillis()
            var tick = 0
            while (isActive) {
                val elapsed = (System.currentTimeMillis() - startMs) / 1000.0
                val phase = elapsed % 30.0
                val w = sin(elapsed * 0.7)
                val w2 = cos(elapsed * 0.4)
                val isShallow = phase >= 22.0
                val depthM = if (isShallow) (3.4 - ((phase - 22.0) / 8.0) * 2.3).coerceAtLeast(1.0) else 5.6 + 0.4 * w
                val stwMps = if (isShallow) 2.8 + 0.1 * w else 5.01 + 0.15 * w

                listener.onTelemetry(
                    TelemetrySnapshot(
                        version = 1,
                        timestampMs = System.currentTimeMillis() - startMs,
                        depthM = depthM,
                        depthOffsetM = 0.30,
                        stwMps = stwMps,
                        sogMps = stwMps + 0.08 * w2,
                        waterTempC = 23.4 + 0.1 * w2,
                        rollDeg = if (isShallow) 0.5 * w else 6.5 + 0.4 * w,
                        pitchDeg = if (isShallow) 1.8 else 6.0 + 0.3 * w2,
                        rpm = if (isShallow) 1450 else (3250 + 55 * w).toInt(),
                        engineTempC = 75.5 + 0.6 * w2,
                        oilPressureKpa = if (isShallow) 295 else (358 + 8 * w).toInt(),
                        batteryV = 13.9,
                        engineHours = 245.3 + elapsed / 3600.0,
                        fuelPct = 78.0,
                        ballastPortPct = 100,
                        ballastStbdPct = 85,
                        ballastCenterPct = 100,
                        tabPortPct = 0,
                        tabStbdPct = if (isShallow) 0 else 75,
                        engineWarnings = 0,
                        pgnCount = 14,
                        fps = 42
                    )
                )

                tick++
                val counterHex = "%02x".format(tick and 0xFF)
                val tabHex = if (isShallow) "00" else "4b"
                listener.onPgn(
                    PgnRecord(
                        pgn = 130816,
                        src = 42,
                        known = false,
                        hz = 2.0,
                        hex = "9f990800${tabHex}${counterHex}00a5",
                        diff = "0000000000010000"
                    )
                )
                if (tick % 2 == 0) {
                    listener.onPgn(
                        PgnRecord(
                            pgn = 65280,
                            src = 42,
                            known = false,
                            hz = 1.0,
                            hex = "9f9910645564${counterHex}55",
                            diff = "0000000000000100"
                        )
                    )
                    listener.onPgn(
                        PgnRecord(
                            pgn = 128267,
                            src = 15,
                            known = true,
                            hz = 1.0,
                            hex = "01320200002c010a",
                            diff = "0101000000000000"
                        )
                    )
                }
                delay(500L)
            }
        }
    }

    override fun stop() {
        job?.cancel()
        job = null
    }
}

class TcpTelemetrySource(
    private val host: String,
    private val port: Int,
    private val listener: TelemetryListener
) : TelemetrySource {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var job: Job? = null
    @Volatile
    private var activeWriter: OutputStreamWriter? = null

    override fun start() {
        stop()
        job = scope.launch {
            while (isActive) {
                var socket: Socket? = null
                try {
                    listener.onStatus(ConnectionStatus.CONNECTING, "Connecting TCP $host:$port...")
                    socket = Socket()
                    socket.connect(InetSocketAddress(host, port), 3000)
                    socket.soTimeout = 5000
                    activeWriter = OutputStreamWriter(socket.getOutputStream(), Charsets.UTF_8)
                    listener.onStatus(ConnectionStatus.CONNECTED, "TCP $host:$port")

                    val reader = BufferedReader(InputStreamReader(socket.getInputStream(), Charsets.UTF_8))
                    while (isActive) {
                        val line = reader.readLine() ?: break
                        when (val msg = TelemetryParser.parseEnvelopeLine(line)) {
                            is ParsedMessage.Telemetry -> listener.onTelemetry(msg.snapshot)
                            is ParsedMessage.Pgn -> listener.onPgn(msg.record)
                            null -> Unit
                        }
                    }
                } catch (e: Exception) {
                    if (isActive) {
                        listener.onStatus(ConnectionStatus.ERROR, "TCP error: ${e.message ?: "disconnected"}")
                    }
                } finally {
                    activeWriter = null
                    try { socket?.close() } catch (_: Exception) {}
                }
                if (isActive) {
                    delay(2000L)
                }
            }
        }
    }

    override fun sendCommand(cmd: String) {
        scope.launch {
            try {
                activeWriter?.apply {
                    write("$cmd\n")
                    flush()
                }
            } catch (_: Exception) {}
        }
    }

    override fun stop() {
        job?.cancel()
        job = null
        activeWriter = null
    }
}

@SuppressLint("MissingPermission")
class BleTelemetrySource(
    private val context: Context,
    private val listener: TelemetryListener
) : TelemetrySource {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var gatt: BluetoothGatt? = null
    private var scanning = false
    private var stopped = true
    private var controlChar: BluetoothGattCharacteristic? = null
    private val pendingCccdQueue = ArrayDeque<BluetoothGattCharacteristic>()

    private val adapter: BluetoothAdapter?
        get() = (context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter

    private val scanCallback = object : ScanCallback() {
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            if (stopped) return
            val device = result.device ?: return
            stopScan()
            listener.onStatus(ConnectionStatus.CONNECTING, "Connecting BLE ${device.name ?: BleProtocol.DEVICE_NAME}...")
            gatt = device.connectGatt(context, false, gattCallback)
        }

        override fun onScanFailed(errorCode: Int) {
            listener.onStatus(ConnectionStatus.ERROR, "BLE scan failed ($errorCode)")
        }
    }

    private val gattCallback = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                listener.onStatus(ConnectionStatus.CONNECTING, "BLE negotiating MTU ${BleProtocol.REQUESTED_MTU}...")
                g.requestMtu(BleProtocol.REQUESTED_MTU)
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                controlChar = null
                g.close()
                gatt = null
                if (!stopped) {
                    listener.onStatus(ConnectionStatus.DISCONNECTED, "BLE disconnected — rescanning...")
                    scope.launch {
                        delay(1500L)
                        if (!stopped) startScan()
                    }
                }
            }
        }

        override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) {
            g.discoverServices()
        }

        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            val svc = g.getService(UUID.fromString(BleProtocol.SERVICE_UUID))
            if (svc == null) {
                listener.onStatus(ConnectionStatus.ERROR, "MoombaN2K GATT service missing")
                return
            }
            controlChar = svc.getCharacteristic(UUID.fromString(BleProtocol.CHAR_CONTROL_UUID))
            pendingCccdQueue.clear()
            svc.getCharacteristic(UUID.fromString(BleProtocol.CHAR_TELEMETRY_UUID))?.let {
                pendingCccdQueue.addLast(it)
            }
            svc.getCharacteristic(UUID.fromString(BleProtocol.CHAR_PGN_SNIFF_UUID))?.let {
                pendingCccdQueue.addLast(it)
            }
            enableNextNotification(g)
            listener.onStatus(ConnectionStatus.CONNECTED, "BLE ${BleProtocol.DEVICE_NAME}")
        }

        override fun onDescriptorWrite(g: BluetoothGatt, descriptor: BluetoothGattDescriptor, status: Int) {
            enableNextNotification(g)
        }

        @Deprecated("Deprecated in API 33")
        override fun onCharacteristicChanged(g: BluetoothGatt, characteristic: BluetoothGattCharacteristic) {
            @Suppress("DEPRECATION")
            val bytes = characteristic.value ?: return
            handleCharacteristicBytes(characteristic.uuid.toString(), bytes)
        }

        override fun onCharacteristicChanged(
            g: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
            value: ByteArray
        ) {
            handleCharacteristicBytes(characteristic.uuid.toString(), value)
        }
    }

    private fun enableNextNotification(g: BluetoothGatt) {
        val ch = pendingCccdQueue.removeFirstOrNull() ?: return
        g.setCharacteristicNotification(ch, true)
        val desc = ch.getDescriptor(UUID.fromString(BleProtocol.CCCD_UUID)) ?: return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            g.writeDescriptor(desc, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE)
        } else {
            @Suppress("DEPRECATION")
            desc.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
            @Suppress("DEPRECATION")
            g.writeDescriptor(desc)
        }
    }

    private fun handleCharacteristicBytes(uuid: String, bytes: ByteArray) {
        val text = bytes.toString(Charsets.UTF_8)
        when (uuid.lowercase()) {
            BleProtocol.CHAR_TELEMETRY_UUID -> TelemetryParser.parseTelemetryJson(text)?.let(listener::onTelemetry)
            BleProtocol.CHAR_PGN_SNIFF_UUID -> TelemetryParser.parsePgnJson(text)?.let(listener::onPgn)
        }
    }

    override fun start() {
        stopped = false
        val bt = adapter
        if (bt == null || !bt.isEnabled) {
            listener.onStatus(ConnectionStatus.ERROR, "Bluetooth unavailable or disabled")
            return
        }
        startScan()
    }

    private fun startScan() {
        val scanner = adapter?.bluetoothLeScanner
        if (scanner == null) {
            listener.onStatus(ConnectionStatus.ERROR, "BLE scanner unavailable")
            return
        }
        val filter = ScanFilter.Builder()
            .setServiceUuid(ParcelUuid(UUID.fromString(BleProtocol.SERVICE_UUID)))
            .build()
        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()
        scanning = true
        listener.onStatus(ConnectionStatus.CONNECTING, "Scanning for ${BleProtocol.DEVICE_NAME}...")
        try {
            scanner.startScan(listOf(filter), settings, scanCallback)
        } catch (se: SecurityException) {
            scanning = false
            listener.onStatus(ConnectionStatus.ERROR, "Grant Bluetooth permission in app")
        }
    }

    private fun stopScan() {
        if (!scanning) return
        scanning = false
        try {
            adapter?.bluetoothLeScanner?.stopScan(scanCallback)
        } catch (_: Exception) {}
    }

    override fun sendCommand(cmd: String) {
        val g = gatt ?: return
        val ch = controlChar ?: return
        val payload = cmd.toByteArray(Charsets.UTF_8)
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                g.writeCharacteristic(ch, payload, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT)
            } else {
                @Suppress("DEPRECATION")
                ch.value = payload
                @Suppress("DEPRECATION")
                g.writeCharacteristic(ch)
            }
        } catch (_: Exception) {}
    }

    override fun stop() {
        stopped = true
        stopScan()
        try {
            gatt?.disconnect()
            gatt?.close()
        } catch (_: Exception) {}
        gatt = null
        controlChar = null
        pendingCccdQueue.clear()
    }
}
