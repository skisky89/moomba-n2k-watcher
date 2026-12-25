package com.moomba.n2kwatcher.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.SeekBar
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.moomba.n2kwatcher.R
import com.moomba.n2kwatcher.car.TelemetryFormatter
import com.moomba.n2kwatcher.data.DataSourceType
import com.moomba.n2kwatcher.data.TelemetryRepository
import com.moomba.n2kwatcher.data.TelemetryUiState
import com.moomba.n2kwatcher.data.UnitSystem
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import java.util.Locale

class MainActivity : AppCompatActivity() {

    private lateinit var tvStatus: TextView
    private lateinit var tvAlert: TextView
    private lateinit var tvDepthTemp: TextView
    private lateinit var tvSpeed: TextView
    private lateinit var tvEngine: TextView
    private lateinit var tvSurf: TextView
    private lateinit var tvTabsAndBus: TextView
    private lateinit var tvAlarmLabel: TextView
    private lateinit var tvPgnLog: TextView
    private lateinit var etTcpHost: EditText
    private lateinit var etTcpPort: EditText
    private lateinit var btnUnits: Button
    private lateinit var cbUnknownOnly: CheckBox

    private val blePermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { results ->
        if (results.values.all { it }) {
            TelemetryRepository.selectSource(DataSourceType.BLE)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        tvStatus = findViewById(R.id.tvStatus)
        tvAlert = findViewById(R.id.tvAlert)
        tvDepthTemp = findViewById(R.id.tvDepthTemp)
        tvSpeed = findViewById(R.id.tvSpeed)
        tvEngine = findViewById(R.id.tvEngine)
        tvSurf = findViewById(R.id.tvSurf)
        tvTabsAndBus = findViewById(R.id.tvTabsAndBus)
        tvAlarmLabel = findViewById(R.id.tvAlarmLabel)
        tvPgnLog = findViewById(R.id.tvPgnLog)
        etTcpHost = findViewById(R.id.etTcpHost)
        etTcpPort = findViewById(R.id.etTcpPort)
        btnUnits = findViewById(R.id.btnUnits)
        cbUnknownOnly = findViewById(R.id.cbUnknownOnly)

        findViewById<Button>(R.id.btnBle).setOnClickListener { startBleWithPermissions() }
        findViewById<Button>(R.id.btnTcp).setOnClickListener {
            val host = etTcpHost.text.toString().trim().ifEmpty { "127.0.0.1" }
            val port = etTcpPort.text.toString().toIntOrNull() ?: 2000
            TelemetryRepository.updateTcpEndpoint(host, port)
            TelemetryRepository.selectSource(DataSourceType.TCP)
        }
        findViewById<Button>(R.id.btnDemo).setOnClickListener {
            TelemetryRepository.selectSource(DataSourceType.DEMO)
        }
        btnUnits.setOnClickListener { TelemetryRepository.toggleUnits() }

        cbUnknownOnly.setOnCheckedChangeListener { _, checked ->
            TelemetryRepository.sendControlCommand(if (checked) "sniff:unknown" else "sniff:on")
            render(TelemetryRepository.state.value)
        }

        findViewById<SeekBar>(R.id.seekAlarm).setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(seekBar: SeekBar?, progress: Int, fromUser: Boolean) {
                val ft = progress.coerceAtLeast(1).toDouble()
                TelemetryRepository.setShallowThresholdFt(ft)
                tvAlarmLabel.text = String.format(Locale.US, "Shallow Alarm: %.1f ft", ft)
            }
            override fun onStartTrackingTouch(seekBar: SeekBar?) {}
            override fun onStopTrackingTouch(seekBar: SeekBar?) {}
        })

        lifecycleScope.launch {
            TelemetryRepository.state.collectLatest { render(it) }
        }
    }

    private fun startBleWithPermissions() {
        val perms = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        } else {
            arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
        }
        val missing = perms.filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isEmpty()) {
            TelemetryRepository.selectSource(DataSourceType.BLE)
        } else {
            blePermissionLauncher.launch(missing.toTypedArray())
        }
    }

    private fun render(state: TelemetryUiState) {
        val s = state.snapshot
        val u = state.unitSystem

        tvStatus.text = "Status: ${state.statusMessage} (${state.source.name})"
        btnUnits.text = if (u == UnitSystem.IMPERIAL) "Imperial" else "Metric"

        if (state.isShallowAlert) {
            tvAlert.visibility = View.VISIBLE
            tvAlert.text = "⚠ SHALLOW DEPTH ALERT: ${TelemetryFormatter.formatDepth(s.depthM, u)}"
        } else {
            tvAlert.visibility = View.GONE
        }

        tvDepthTemp.text = "Depth: ${TelemetryFormatter.formatDepth(s.depthM, u)}  |  Water: ${TelemetryFormatter.formatTemp(s.waterTempC, u)}"
        tvSpeed.text = "STW: ${TelemetryFormatter.formatSpeed(s.stwMps, u)}  |  SOG: ${TelemetryFormatter.formatSpeed(s.sogMps, u)}"
        tvEngine.text = "RPM: ${s.rpm ?: "--"}  |  Temp: ${TelemetryFormatter.formatTemp(s.engineTempC, u)}  |  Oil: ${TelemetryFormatter.formatPressure(s.oilPressureKpa, u)}  |  Batt: ${s.batteryV?.let { String.format(Locale.US, "%.2fV", it) } ?: "--"}"
        tvSurf.text = "Heel: ${s.rollDeg?.let { String.format(Locale.US, "%+.1f°", it) } ?: "--"}  |  Pitch: ${s.pitchDeg?.let { String.format(Locale.US, "%+.1f°", it) } ?: "--"}  |  Fuel: ${s.fuelPct?.let { String.format(Locale.US, "%.0f%%", it) } ?: "--"}  |  Ballast: ${s.ballastPortPct ?: "--"}/${s.ballastStbdPct ?: "--"}/${s.ballastCenterPct ?: "--"}%"
        tvTabsAndBus.text = "Tabs P/S: ${s.tabPortPct ?: "--"}%/${s.tabStbdPct ?: "--"}%  |  Bus: ${s.pgnCount} PGNs · ${s.fps} fps"

        val recs = if (cbUnknownOnly.isChecked) state.pgnRecords.filter { !it.known } else state.pgnRecords
        if (recs.isEmpty()) {
            tvPgnLog.text = if (cbUnknownOnly.isChecked) "No unknown PGNs seen yet." else "Waiting for PGN frames..."
        } else {
            tvPgnLog.text = recs.take(16).joinToString("\n") { rec ->
                val f = TelemetryFormatter.formatPgnRow(rec)
                "${f.title}\n  ${f.text}"
            }
        }
    }
}
