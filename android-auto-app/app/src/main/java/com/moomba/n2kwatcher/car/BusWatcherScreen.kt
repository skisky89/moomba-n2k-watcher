package com.moomba.n2kwatcher.car

import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Action
import androidx.car.app.model.ActionStrip
import androidx.car.app.model.ItemList
import androidx.car.app.model.ListTemplate
import androidx.car.app.model.Row
import androidx.car.app.model.Template
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import com.moomba.n2kwatcher.data.TelemetryRepository
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch

class BusWatcherScreen(carContext: CarContext) : Screen(carContext) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var collectorJob: Job? = null
    private var lastInvalidateMs = 0L
    private var unknownOnly = false

    init {
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onStart(owner: LifecycleOwner) {
                collectorJob = scope.launch {
                    TelemetryRepository.state.collectLatest {
                        val now = System.currentTimeMillis()
                        if (now - lastInvalidateMs >= 1000L) {
                            lastInvalidateMs = now
                            invalidate()
                        }
                    }
                }
            }

            override fun onStop(owner: LifecycleOwner) {
                collectorJob?.cancel()
                collectorJob = null
            }
        })
    }

    override fun onGetTemplate(): Template {
        val state = TelemetryRepository.state.value
        val filtered = if (unknownOnly) {
            state.pgnRecords.filter { !it.known }
        } else {
            state.pgnRecords
        }

        val listBuilder = ItemList.Builder()
            .setNoItemsMessage(if (unknownOnly) "No unknown PGNs seen yet" else "Waiting for NMEA 2000 PGNs...")

        // Limit to 6 items to stay within Android Auto driving-mode list caps
        filtered.take(6).forEach { rec ->
            val fmt = TelemetryFormatter.formatPgnRow(rec)
            listBuilder.addItem(
                Row.Builder()
                    .setTitle(fmt.title)
                    .addText(fmt.text)
                    .build()
            )
        }

        val toggleLabel = if (unknownOnly) "Show All" else "Unknown"
        val actionStrip = ActionStrip.Builder()
            .addAction(
                Action.Builder()
                    .setTitle(toggleLabel)
                    .setOnClickListener {
                        unknownOnly = !unknownOnly
                        TelemetryRepository.sendControlCommand(if (unknownOnly) "sniff:unknown" else "sniff:on")
                        invalidate()
                    }
                    .build()
            )
            .build()

        return ListTemplate.Builder()
            .setTitle(if (unknownOnly) "Unknown Moomba PGNs" else "PGN Bus Watcher")
            .setHeaderAction(Action.BACK)
            .setActionStrip(actionStrip)
            .setSingleList(listBuilder.build())
            .build()
    }
}
