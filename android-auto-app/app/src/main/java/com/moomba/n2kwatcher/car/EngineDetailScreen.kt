package com.moomba.n2kwatcher.car

import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Action
import androidx.car.app.model.Pane
import androidx.car.app.model.PaneTemplate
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

class EngineDetailScreen(carContext: CarContext) : Screen(carContext) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var collectorJob: Job? = null
    private var lastInvalidateMs = 0L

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
        val paneBuilder = Pane.Builder()
        TelemetryFormatter.engineRows(TelemetryRepository.state.value).take(4).forEach { row ->
            paneBuilder.addRow(
                Row.Builder()
                    .setTitle(row.title)
                    .addText(row.text)
                    .build()
            )
        }
        return PaneTemplate.Builder(paneBuilder.build())
            .setTitle("Indmar Engine & Surf Tabs")
            .setHeaderAction(Action.BACK)
            .build()
    }
}
