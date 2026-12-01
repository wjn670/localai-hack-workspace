# Clips (D). Videos live in the shared Drive folder, never in git.

URLs found by a browser agent that opened each video (2026-12-01). Timestamps are approximate: **D must still watch each clip and confirm
the expected result before the clip is locked.** Name = suggested file name in Drive. Split: `tune` or `test` (test is locked, nobody tunes on it).

| Name | URL | What happens | Expected result | Split |
|---|---|---|---|---|
| night_medicwest_oncoming | https://www.youtube.com/watch?v=VrSw0dO-_40 | Night, US ambulance red/white/blue lights oncoming, passes left (10 s) | ALERT ~0:04-0:10 | tune |
| night_ambulance_trafficjam | https://www.youtube.com/watch?v=fKKm7Q-mQD4 | Night, stopped highway, ambulance weaves past ahead (30 s) | ALERT ~0:15-0:24 | tune |
| day_uk_ambulance_overtake | https://www.youtube.com/watch?v=E_EZMbiw1Yg | Day, UK, we are pulled over, ambulance (blue) overtakes and goes far ahead (1:09) | ALERT ~0:35-0:50 (small/far) | tune |
| day_belfast_far | https://www.youtube.com/watch?v=fKjlC3vLjOw | Day, small ambulance far ahead, blue lights (23 s) | ALERT ~0:06-0:20 (far) | test |
| fisheye_ny_ems | https://www.youtube.com/watch?v=wC5Vk2q8tGM | Wide-angle Viofo, ambulance crosses intersection ahead (16 s) | ALERT ~0:08-0:15 | tune |
| fisheye_bucharest_rain | https://www.youtube.com/watch?v=cbzaigS98HE | Wide-angle 70mai, rain, ambulance blue through junction (1:00) | ALERT ~0:23-0:26 | test |
| pl_przepuszczanie_karetki | https://www.youtube.com/watch?v=p1x9VV6fZpc | Polish road, blue-only ambulance overtakes on right (36 s) | ALERT ~0:15-0:25 (blue only) | tune |
| pl_nieprzepuszczenie_karetki | https://www.youtube.com/watch?v=Y79KiH0WOzY | Polish, ambulance blue approaches from behind (32 s) | ALERT ~0:14-0:22 (blue only) | tune |
| us_minneapolis_code3 | https://www.youtube.com/watch?v=AuLHKtA9w0w | Heavy traffic, ambulance + police red/white (41 s) | ALERT ~0:09-0:35 | tune |
| us_medicwest_intersection | https://www.youtube.com/watch?v=CAIDeDtU6j4 | Truck dashcam, ambulance red/white clears intersection (25 s) | ALERT ~0:13-0:20 | test |
| trap_ambulance_lights_off | https://www.youtube.com/watch?v=rrNDICjzHSI | Ambulance rolls a stop sign with lights OFF (17 s) | NO ALERT | tune |
| trap_polish_police_lights_off | https://www.youtube.com/watch?v=rlsuT5WdvGI | Polish police car U-turn, roof lights OFF (28 s) | NO ALERT | test |
| trap_recovery_truck_roadworks | https://www.youtube.com/watch?v=70n_p_EPts0 | UK, flatbed recovery truck + roadworks red signals (16 s) | NO ALERT | tune |
| trap_brakelights_roadworks | https://www.youtube.com/watch?v=g5WNclo-FCY | Roadworks queue, brake lights, temporary signals (1:27) | NO ALERT | tune |
| still_dallas_police_roadside | https://www.youtube.com/watch?v=p1iqiXNRALQ | We drive past stationary police cruiser flashing (2:57) | ALERT (stationary) ~2:18-2:25 | tune |
| still_largo_police_overpass | https://www.youtube.com/watch?v=0arITLB9Fso | We drive past stationary police cruiser flashing (7 s) | ALERT (stationary) ~0:02-0:05 | test |
| lowq_russia_pedestrian | https://www.youtube.com/watch?v=PXpc1JBCIeU | Low-res 2012 dashcam, ambulance brakes for pedestrian (21 s) | UNSURE: lights barely visible, check | tune |
| lowq_russia_03 | https://www.youtube.com/watch?v=-vpKk_Sd-mY | Low-quality 2013 dashcam, yellow ambulance ahead (53 s) | UNSURE: lights subtle ~0:40-0:53, check | test |

## Still missing (hunt more)
- Hazards, turn signals, red/blue billboards, traffic lights, amber beacons (tow truck) as separate traps
- Fire engine clips, and clips from more countries (Germany, Asia)
- Our car moving while the ambulance stands still with lights on (only police examples so far)
- Download the files into the Drive folder (D, from the URLs above)
</Content>
