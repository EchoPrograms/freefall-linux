"""Writes test/alexa_reference.json: what the laptop's Python decides and builds, for AlexaTest.java to compare with.
Run on a computer with the installed app, then commit the output. No network, no account.

    ~/.local/opt/freefall/squashfs-root/python/bin/python3 -I alexa_reference.py
"""
import json
import subprocess
import sys
from pathlib import Path

APP = Path.home() / ".local/opt/freefall"

# The request bodies need the library, which lives in the Python 3.13 environment.
BODIES = r"""
import asyncio, json, sys
from types import SimpleNamespace as N
from aioamazondevices.implementation.sequence import AmazonSequenceHandler
from aioamazondevices.structures import AmazonSequenceNode, AmazonSequenceType as T

async def main():
    sent = []
    class Http:
        async def session_request(self, method, url, input_data, json_data):
            sent.append(input_data)
    state = N(login_stored_data={"x": 1}, language="en-US", account_customer_id="CUSTOMER",
              alexa_website_url=__import__("yarl").URL("https://alexa.amazon.com"))
    handler = AmazonSequenceHandler(Http(), state)
    echo = lambda n: N(serial_number=f"SERIAL{n}", device_type=f"TYPE{n}", device_cluster_members={})
    out = {}
    for name, kind, body, provider, echos in (("text", T.TextCommand, "turn off the lights", None, [1]),
                                              ("pair", T.TextCommand, "turn off the lights", None, [2, 3]),
                                              ("song", T.Music, "thriller by michael jackson", "SPOTIFY", [1]),
                                              ("stop", T.Stop, "", None, [1])):
        nodes = [AmazonSequenceNode(message_type=kind, message_body=body, music_provider_id=provider, device=echo(n),
                                    operation_node=handler._build_operation_node(echo(n), kind, body, provider)) for n in echos]
        sent.clear()
        await handler._post_sequences(nodes)
        out[name] = dict(sent[0], sequenceJson=json.loads(sent[0]["sequenceJson"]))
    print(json.dumps(out))

asyncio.run(main())
"""

sys.path.insert(0, str(APP / "gui"))
sys.dont_write_bytecode = True
import alexa  # noqa: E402

GOOD = ["turn off the lights", "Turn off the kitchen lights.", "please turn on the lamp", "Can you dim the bedroom light?",
        "Alexa, switch off the porchlight", "set the lamp to 40 percent", "make the lights warmer", "change the light strip to blue",
        "brighten the chandelier", "put the desk lamp on", "turn on the nightlight", "turn off all the lights", "turn on the outdoor lights",
        "turn on lamp A and set it to blue", "raise lamp A to 80 percent", "lower the lights", "increase lamp A brightness", "turn off the garage light",
        "turn on the fireplace light", "turn off the kitchen", "turn it off", "turn off the lights and play music", "turn on the fan", "turn off the TV",
        "close the blinds"]
BAD = ["turn off the lights and unlock the door", "turn on the light in the garage", "turn off the lights. Then order pizza",
       "turn off the lights. Then play music", "turn off the lights. Goodbye", "unlock the front door", "open the garage door", "unlock the door lights",
       "turn off the heater", "turn off the lights and the oven", "turn on the fireplace", "turn off the plug of the lamp", "open Sleep Sounds",
       "activate movie night", "turn off everything and the lights", "turn off all devices and lights", "turn on the light and call mom",
       "buy a light bulb", "set an alarm with the lights", "what lights are on", "start the light routine", "drop in on the lamp",
       "turn on the lights\nunlock", "turn on the " + "very " * 30 + "light"]
SALE = ["order paper towels", "buy a light bulb", "get me more paper towels", "reorder batteries", "Alexa, purchase it", "yes", "add milk to my cart",
        "put batteries in my basket", "turn off the lights and order pizza", "turn off the lights and get me paper towels", "I need batteries",
        "turn off the lights. Paper towels please", "start my free trial", "start a subscription to Music Unlimited", "make a purchase", "make a donation",
        "turn on voice purchasing", "rent a movie", "play a movie rental", "book a taxi", "compra papel", "bestell Batterien", "tell alexa to buy it",
        "make Alexa re-order soap", "turn on the lights\nbuy it", "ask Domino's to deliver", "set up a pre-order", "set the heating to 20 degrees",
        "play some jazz", "turn on the book light"]
SONGS = ["Play Thriller by Michael Jackson on the Studio Dot.", "please play Don't Stop Believin' on Robin's Echo Dot",
         "Alexa, play Dancing on the Ceiling on Attic Dot, please", "tell Alexa to play Mr. Brightside on my Echo",
         "On the studio dot, play All I Want for Christmas Is You", "play Hello on Spotify on the Echo Show", "play Hello on the Echo Show from Spotify",
         "play rock and roll on Alexa", "play Thriller", "play Thriller on the lamp", "don't play Thriller on Studio Dot",
         "play Hello on Amazon Music on Studio Dot", "play Thriller on Studio Dot, no wait, on Attic Dot",
         "play Hello on Studio Dot and play Bye on Attic Dot", "play Hello. Then unlock the door on Studio Dot",
         "play Hello on Studio Dot and unlock the door", "play it on Studio Dot", "play the next song on Studio Dot", "play the news on Studio Dot",
         "play on the Studio Dot", "play Hello on Studio Dot in ten minutes", "what plays on Studio Dot", "play " + "very " * 30 + "long on Studio Dot"]
HUSH = ["Stop the music on the Studio Dot.", "please pause the music on my Echo Dot", "stop playing on Robin's Echo Dot",
        "turn off the music on the garage echo", "On the attic dot, stop the music, please", "stop", "stop the music", "stop talking to Alexa",
        "don't stop the music on Studio Dot", "turn off the lamp on Studio Dot", "turn off Studio Dot", "stop the alarm on Studio Dot",
        "stop the music on Studio Dot and unlock the door", "play Don't Stop the Music on Studio Dot", "stop it on Studio Dot, no, on Attic Dot"]
MORE = """
Turn ON the Lights!
TURN OFF THE LIGHTS???
  turn off the lights  ,
hey alexa, please turn off the lights
can you please could you turn off the lights
alexaturn off the lights
alexander turn off the lights
turn off the lights;
turn off the lights; unlock
turn off the lights!unlock
turn off the lights.unlock
turn off the lights. 
turn off the lights.\t
turn off the lights\r\nbuy milk
turn off the lights\u2028buy milk
turn\u00a0off the lights
unlock the lamp
lock the back door
open the window
shut the gate
close the garage
disarm the security system
arm the alarm
turn on the camera
turn off the cameras
turn on the stove
turn on the cooker
set the thermostat to 70
turn on the fire
turn on the outlet
turn off the socket
turn off the freezer
turn off the fridge
turn on the water
open the valve
start the pump
turn on the kettle
turn on the iron
turn off the router
announce dinner is ready
turn on the announcement
send a text
turn on message light
delete the lamp
remove the lights
turn off every smart device
turn off all kitchen devices
turn off all the devices
set a routine
turn on dropping in
turn on drop-in
turn off the porch lights and the alarm
turn off the alarm light
turn on the security lights
turn on the gate lamps
turn off the water lamp
turn on the heating lamp
turn off the oven light and the oven
dim the lights to 10%
dim the lights to 10 percent, then turn on the fan
set the bedroom lights to warm white
make it brighter
darken the room
mute the TV
unmute the television
pause the TV
resume the vacuum
stop the vacuum
play music in the kitchen
start the dishwasher
activate away mode
deactivate the alarm
open the blinds
lower the volume
raise the temperature
increase the fan speed
decrease the brightness of the lamp
switch the leds to red
turn on the LED strips
turn off the bulbs
turn off the lightbulb
turn on the light bulb
turn on the chandeliers
light the lantern
turn on the lanterns
turn on the headlight
turn on the spotlight
turn on the flood lights
turn on the downlights
turn on the ceiling lamp
turn on the sidelight
turn off the delight
turn off the élamp
turn off the café lights
éteins la lumière
turn off the Küche lights
turn off Zoë's lamp
turn on the lights and buy milk
turn on the lights and purchase it
turn on the lights and pay the bill
turn on the lights and check out
turn on the lights, then checkout
set the shopping list
turn on the bookshelf light
turn on the book case lamp
turn on the booklight
turn on the bookings
turn on the gift lamp
turn on the deal
set the tip lamp
turn on the upgrade
turn on whatever I want
turn off the lights and add eggs
make me a sandwich and order it
put the paid lamp on
reserve a table
please
alexa
hey
.

turn
turned off the lights
turning off the lights
turnip soup
can you turn off the lights please
turn off the lights please
turn off the lights, please
play Yesterday on the kitchen echo dot
play yesterday on echo
play Yesterday on the Echo Pop
play Yesterday on my living room echo show
play Yesterday on the very big old living room dot
play Yesterday on Kim's Echo Studio
play Yesterday on Kim’s Echo Flex
on my echo plus play Yesterday
on the echo spot, play Yesterday please
on attic dot, play Yesterday with spotify
play Yesterday using Spotify on attic dot
play Yesterday, on spotify on attic dot
play Yesterday on attic dot on youtube
play Yesterday from my library on attic dot
play Yesterday on tunein on attic dot
play Yesterday on iheart radio on attic dot
play Yesterday on pandora on attic dot
play songs by Queen on Studio Dot
play a podcast on Studio Dot
play my audio book on Studio Dot
play audiobooks on Studio Dot
play the radio on Studio Dot
play a video game on Studio Dot
play them again on Studio Dot
play that song again on Studio Dot
play this one on Studio Dot
play those tracks now on Studio Dot
play the same song on Studio Dot
play the last track again on Studio Dot
play Feat. Someone on Studio Dot
play Song feat. Somebody on Studio Dot
play Dr. Feelgood on Studio Dot
play Mrs. Robinson on Studio Dot
play Ms. Jackson on Studio Dot
play St. Anger on Studio Dot
play Ft. Worth Blues on Studio Dot
play Us vs. Them on Studio Dot
play Vol. Four on Studio Dot
play Help! on Studio Dot
play Hey, Soul Sister on Studio Dot
play Rock and Roll All Nite on Studio Dot
play Stop and Stare on Studio Dot
play Wake Me Up Before You Go-Go on Studio Dot
play Paint It Black and then turn off the lights on Studio Dot
play Paint It Black, then turn off the lights on Studio Dot
play Paint It Black after that play Angie on Studio Dot
ask alexa to play Angie on Studio Dot
play Angie on Alexa.
play   Angie   on   Studio   Dot
play Angie on Studio Dot, please.
play Angie on Studio Dot please!
stop music on Studio Dot
pause spotify on Studio Dot
shut off the music on Studio Dot
stop the songs on Studio Dot
stop the playback on Studio Dot
pause playing my music on Studio Dot
stop this song on Studio Dot
turn off that music on Studio Dot
on Studio Dot pause
on my echo stop playing music
tell alexa to stop the music on my echo
ask alexa to pause on the kitchen echo
stop on the lamp
stop the music in the kitchen
""".split("\n")
SPOKEN = ["the Studio Dot", "studio dot", "Robin's Echo Dot", "robins dot", "the attic echo", "the studios dot", "the Echo Show", "my Echo Dot", "echo",
          "the kitchen dot", "the garage echo", "attic", "attik dot", "studo dot", "the office alexa", "kims echo", "kitchen echo dot", "the kitchn",
          "living room dot", "show", "the echo spot", "upstairs dot", "studioattic dot", "dot studio", "robin dot", "robins echo pop"]
NAMES = ["Studio Dot", "Attic Dot", "Robins Echo Dot", "Garage", "Echo Show", "Kitchen Echo", "Living Room Echo Show", "Kim's Echo",
         "Echo Dot", "Office", "Upstairs Alexa"]

sentences = list(dict.fromkeys(GOOD + BAD + SALE + SONGS + HUSH + MORE))


class Unit:
    voice_control_supported, device_family, online = True, "ECHO", True

    def __init__(self, name):
        self.account_name = name


link = alexa.Link()
link.device = Unit("")  # The chosen one.
link.api = type("Api", (), {"_device_handler": type("Handler", (), {"devices": {name: Unit(name) for name in NAMES}})})


def echo(spoken):
    try:
        return link.echo(spoken).account_name
    except LookupError:
        return None


bodies = subprocess.run([APP / "alexa-env/bin/python", "-I", "-B", "-c", BODIES], capture_output=True, text=True, check=True)
out = Path(__file__).resolve().with_name("alexa_reference.json")
rows = [json.dumps([t, alexa.allowed(t), alexa.harmless(t), alexa.song(t), alexa.hush(t)]) for t in sentences]
out.write_text('{"sentences":[\n' + ",\n".join(rows) + '\n],\n"names":' + json.dumps(NAMES) + ',\n"echos":'
               + json.dumps([[s, echo(s)] for s in SPOKEN]) + ',\n"bodies":' + bodies.stdout.strip() + "}\n")
print(f"{len(rows)} sentences, {len(SPOKEN)} Echo names, {len(json.loads(bodies.stdout))} bodies")
