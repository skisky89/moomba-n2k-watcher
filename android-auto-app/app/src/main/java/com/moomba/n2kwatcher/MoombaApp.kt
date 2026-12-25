package com.moomba.n2kwatcher

import android.app.Application
import com.moomba.n2kwatcher.data.DataSourceType
import com.moomba.n2kwatcher.data.TelemetryRepository

class MoombaApp : Application() {
    override fun onCreate() {
        super.onCreate()
        TelemetryRepository.init(this)
        // Start on Built-in Demo so the Android Auto dashboard works immediately on first launch
        TelemetryRepository.selectSource(DataSourceType.DEMO)
    }
}
