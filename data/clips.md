# Clips (D). Videos live in the shared Drive folder, never in git.

URLs verified in YouTube (2026-12-01). Timestamps are approximate: **D confirms exact start/end frames in the Pulse Labeler
before locking.** `Name` = exact `.mp4` filename in Drive (without `.mp4`). Split: **24 `tune` / 12 `test`** (`test` is locked, nobody tunes on it).

| Name | URL | What happens | Expected result | Split |
|---|---|---|---|---|
| night_medicwest_oncoming | https://www.youtube.com/watch?v=VrSw0dO-_40 | Night, US ambulance red/white/blue lights oncoming, passes left (10 s) | ALERT ~0:04-0:10 | tune |
| night_ambulance_trafficjam | https://www.youtube.com/watch?v=fKKm7Q-mQD4 | Night, stopped highway, ambulance weaves past ahead (30 s) | ALERT ~0:15-0:24 | tune |
| day_uk_ambulance_overtake | https://www.youtube.com/watch?v=E_EZMbiw1Yg | Day, UK, pulled over, ambulance (blue) overtakes and goes far ahead (1:09) | ALERT ~0:35-0:50 (small/far) | tune |
| day_belfast_far | https://www.youtube.com/watch?v=fKjlC3vLjOw | Day, small ambulance far ahead, blue lights (23 s) | ALERT ~0:06-0:20 (far) | test |
| fisheye_ny_ems | https://www.youtube.com/watch?v=wC5Vk2q8tGM | Wide-angle Viofo, ambulance crosses intersection ahead (16 s) | ALERT ~0:08-0:15 | tune |
| fisheye_bucharest_rain | https://www.youtube.com/watch?v=cbzaigS98HE | Wide-angle 70mai, rain, ambulance blue through junction (1:00) | ALERT ~0:23-0:26 | test |
| pl_przepuszczanie_karetki | https://www.youtube.com/watch?v=p1x9VV6fZpc | Polish road, blue-only ambulance overtakes on right (36 s) | ALERT ~0:15-0:25 (blue only) | tune |
| pl_nieprzepuszczenie_karetki | https://www.youtube.com/watch?v=Y79KiH0WOzY | Polish, ambulance blue approaches from behind (32 s) | ALERT ~0:14-0:22 (blue only) | tune |
| us_minneapolis_code3 | https://www.youtube.com/watch?v=AuLHKtA9w0w | Heavy traffic, ambulance + police red/white (41 s) | ALERT ~0:09-0:35 | tune |
| us_medicwest_intersection | https://www.youtube.com/watch?v=CAIDeDtU6j4 | Truck dashcam, ambulance red/white clears intersection (25 s) | ALERT ~0:13-0:20 | test |
| day_au_fire_engine | https://www.youtube.com/watch?v=o_C7HHjPdZk | Day, Melbourne highway, red fire engine with flashing lights speeds past left (40 s) | ALERT ~0:30-0:34 | tune |
| still_ambulance_shoulder | https://www.youtube.com/watch?v=H1yqcDCQB7M | Day, we drive past stationary ambulance on right shoulder with active lights (16 s) | ALERT (stationary) ~0:11-0:15 | tune |
| still_dallas_police_roadside | https://www.youtube.com/watch?v=p1iqiXNRALQ | We drive past stationary police cruiser flashing on right shoulder (2:57) | ALERT (stationary) ~2:18-2:25 | tune |
| still_largo_police_overpass | https://www.youtube.com/watch?v=0arITLB9Fso | We drive past stationary police cruiser flashing on overpass (7 s) | ALERT (stationary) ~0:02-0:05 | test |
| lowq_russia_pedestrian | https://www.youtube.com/watch?v=PXpc1JBCIeU | Low-res 2012 dashcam, ambulance brakes for pedestrian (21 s) | UNSURE: lights barely visible, check | tune |
| lowq_russia_03 | https://www.youtube.com/watch?v=-vpKk_Sd-mY | Low-quality 2013 dashcam, yellow ambulance ahead (53 s) | UNSURE: lights subtle ~0:40-0:53, check | test |
| trap_ambulance_lights_off | https://www.youtube.com/watch?v=rrNDICjzHSI | Ambulance rolls a stop sign with lights OFF (17 s) | NO ALERT (lights off) | tune |
| trap_polish_police_lights_off | https://www.youtube.com/watch?v=rlsuT5WdvGI | Polish police car U-turn, roof lights OFF (28 s) | NO ALERT (lights off) | test |
| trap_hazard_lights | https://www.youtube.com/watch?v=sQeitQn2Gbc | Day, semi-truck merges ahead and blinks amber hazard lights ~0:26 (33 s) | NO ALERT (hazard/turn signal) | tune |
| trap_amber_snowplow | https://www.youtube.com/watch?v=SuEI5bU4wFw | Day, passing municipal snow removal truck with flashing amber beacons ~0:16-0:33 (49 s) | NO ALERT (amber work beacon) | test |
| trap_night_billboards | https://www.youtube.com/watch?v=dAP8UgUhsAk | Night city driving past bright red/blue/white LED storefront signs and billboards (39 s) | NO ALERT (billboards/neon) | tune |
| trap_rain_traffic_lights | https://www.youtube.com/watch?v=Ae8MejLooLg | Rainy intersection with glowing red/amber overhead traffic lights (18 s) | NO ALERT (traffic lights) | test |
| trap_recovery_truck_roadworks | https://www.youtube.com/watch?v=70n_p_EPts0 | UK, flatbed recovery truck + roadworks red signals (16 s) | NO ALERT (roadworks) | tune |
| trap_brakelights_roadworks | https://www.youtube.com/watch?v=g5WNclo-FCY | Roadworks queue, bright brake lights, temporary signals (1:27) | NO ALERT (brake lights) | tune |
| pl_straz_pozarna_czolowka | https://www.youtube.com/watch?v=gPrtAQKYF1E | Polish narrow road, fire engine with active blue lights oncoming head-on (38 s) | ALERT (blue only, approaching) | tune |
| pl_policja_skrzyzowanie | https://www.youtube.com/watch?v=3Da18SFfPdg | Polish intersection, police cruiser with active blue lights swerves around car (54 s) | ALERT (blue only) | test |
| pl_policja_nieoznakowane_bmw | https://www.youtube.com/watch?v=8skisYT04Io | Polish S5 highway, unmarked police BMW activates concealed blue strobes and pulls ahead (59 s) | ALERT (unmarked car, blue strobes, receding) | tune |
| us_lasvegas_firetruck_code3 | https://www.youtube.com/watch?v=SXRL_azG07E | Wide-angle Vantrue 4K dashcam, Las Vegas fire truck running Code 3 red/white lights (15 s) | ALERT (fire truck, 4K fisheye) | test |
| us_firetruck_lights_no_siren | https://www.youtube.com/watch?v=ObHHIzlF_ks | Intersection, fire engine approaches with flashing red/white lights ON and siren OFF (42 s) | ALERT (lights only, no siren) | tune |
| us_chp_highway_pullover | https://www.youtube.com/watch?v=5S88L_OlNPQ | Highway dashcam, CHP police cruiser activates red/blue lights to pursue speeder ahead (46 s) | ALERT (approaching -> receding) | tune |
| snow_ambulance_yielding | https://www.youtube.com/watch?v=b94V1dOfk5w | Winter snow-covered road, yielding to approaching ambulance with active flashing lights (31 s) | ALERT (snow/winter glare) | tune |
| trap_firetruck_lights_off | https://www.youtube.com/watch?v=r3UTozBnhAQ | Intersection dashcam, red fire truck crosses red light with emergency lights OFF (15 s) | NO ALERT (lights off) | test |
| trap_seattle_dark_tunnel | https://www.youtube.com/watch?v=BtMWpwsRuys | Driving through dark Seattle highway tunnel with repeating overhead lights and exit glare (1:00) | NO ALERT (tunnel repeating lights) | tune |
| trap_night_headlight_glare | https://www.youtube.com/watch?v=bPy2LbixpYw | Night 60 FPS Viofo dashcam, bright oncoming headlight glare and road reflections (30 s) | NO ALERT (60 FPS + night glare) | test |
| trap_flashing_yellow_turn | https://www.youtube.com/watch?v=yCLim12gtPw | Intersection with flashing yellow left-turn traffic arrow and waiting car blinker (17 s) | NO ALERT (flashing yellow signal + turn signal) | tune |
| trap_school_bus_red_lights | https://www.youtube.com/watch?v=pCu8hGFHlBY | Stopped near yellow school bus with alternating flashing red stop-arm warning lights (26 s) | NO ALERT (school bus stop lights) | tune |

## Remaining manual step (D)
- Download H.264 `.mp4` files named `<Name>.mp4` into the shared Drive folder, confirm expected results by eye, and label exact frames into `data/labels.csv` (`data/labels/<Name>.json`).
