package com.moomba.n2kwatcher.car

import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Action
import androidx.car.app.model.ItemList
import androidx.car.app.model.ListTemplate
import androidx.car.app.model.Row
import androidx.car.app.model.Template
import com.moomba.n2kwatcher.data.DataSourceType
import com.moomba.n2kwatcher.data.TelemetryRepository
import com.moomba.n2kwatcher.data.UnitSystem

class SourceSelectScreen(carContext: CarContext) : Screen(carContext) {

    override fun onGetTemplate(): Template {
        val state = TelemetryRepository.state.value
        val activeTag = { s: DataSourceType -> if (state.source == s) " (Active)" else "" }
        val unitLabel = if (state.unitSystem == UnitSystem.IMPERIAL) "Imperial (ft/mph/°F/psi)" else "Metric (m/kt/°C/kPa)"

        val list = ItemList.Builder()
            .addItem(
                Row.Builder()
                    .setTitle("BLE Gateway: MoombaN2K${activeTag(DataSourceType.BLE)}")
                    .addText("ESP32 + SN65HVD230 or Pi BlueZ (recommended on boat)")
                    .setOnClickListener {
                        TelemetryRepository.selectSource(DataSourceType.BLE)
                        screenManager.pop()
                    }
                    .build()
            )
            .addItem(
                Row.Builder()
                    .setTitle("TCP Simulator${activeTag(DataSourceType.TCP)}")
                    .addText("${state.tcpHost}:${state.tcpPort} (via adb reverse or LAN)")
                    .setOnClickListener {
                        TelemetryRepository.selectSource(DataSourceType.TCP)
                        screenManager.pop()
                    }
                    .build()
            )
            .addItem(
                Row.Builder()
                    .setTitle("Built-in Demo${activeTag(DataSourceType.DEMO)}")
                    .addText("Simulated 2019 Moomba Craz surf session")
                    .setOnClickListener {
                        TelemetryRepository.selectSource(DataSourceType.DEMO)
                        screenManager.pop()
                    }
                    .build()
            )
            .addItem(
                Row.Builder()
                    .setTitle("Units: $unitLabel")
                    .addText("Tap to toggle Imperial / Metric")
                    .setOnClickListener {
                        TelemetryRepository.toggleUnits()
                        invalidate()
                    }
                    .build()
            )
            .build()

        return ListTemplate.Builder()
            .setTitle("Source & Units")
            .setHeaderAction(Action.BACK)
            .setSingleList(list)
            .build()
    }
}
