# Waybar custom/weather: current conditions from OpenWeatherMap.
#   in:  /data/2.5/weather response (units=imperial)
#   out: {text, tooltip, class}, class being the lowercased condition

.weather[0] as $w
| ($w.icon | endswith("n")) as $night
| {
    Clear: (if $night then "󰖔" else "󰖙" end),
    Clouds: (if $w.id == 801 then "󰖕" else "󰖐" end),
    Rain: "󰖗", Drizzle: "󰖗", Thunderstorm: "󰖓", Snow: "󰖘"
  }[$w.main] // "󰖑" as $icon
| {
    text: "\($icon) \($w.main) \(.main.temp | round)°",
    tooltip: "\(.name): \($w.description)\nfeels like \(.main.feels_like | round)°, humidity \(.main.humidity)%\nwind \(.wind.speed | round) mph",
    class: ($w.main | ascii_downcase)
  }
