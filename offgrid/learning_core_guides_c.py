"""Study guide source data for navigation, radio, toolcraft, animal care and textiles topics."""

from __future__ import annotations

from typing import Any, Dict

GUIDES: Dict[str, Any] = {}

GUIDES["navigation-map-compass"] = (
    [
        "A map and compass still work when batteries fail. Orient the map to north, set the bearing to your destination and pick a visible landmark on that line. A bearing is the angle between north and the direction you want to walk.",
        "Before you leave, share your route and return time with someone. Walk, count distance and check each landmark against the map. If the ground does not match the map, stop and check your position instead of walking on.",
    ],
    [
        ("bearing", "The angle between north and the direction you want to travel."),
        ("orient the map", "Turn the map so its north lines line up with compass north."),
        ("landmark", "A clear feature on the ground that you can find on the map."),
        ("return time", "The time you plan to be back, shared with a contact before you leave."),
    ],
    [
        ("How do you check that a compass bearing is correct?", "Line up the map and compass, then match the bearing to a visible landmark."),
        ("What is the order of a simple map-and-compass walk?", "Orient the map to north, set the bearing and find a landmark, then walk, count distance and check the next landmark."),
        ("Does a compass work without batteries?", "Yes. A compass needs no battery, but it still needs a map and a route plan to be useful."),
        ("What do you do when the landmarks do not match the map?", "Stop and check your position. Turn back before dark or bad weather and call for help."),
    ],
    (
        "You follow a bearing for ten minutes, but the stream on the map does not match the stream beside you. What do you do?",
        "Stop, check your position with the map and compass, and turn back by a known route if you cannot match the ground.",
        "Walking on with a wrong position puts you farther from help. Stopping makes the error small enough to fix.",
    ),
    [
        "Walking without a route plan or shared return time.",
        "Setting a bearing and never checking landmarks on the way.",
        "Continuing after the ground stops matching the map.",
    ],
    [
        "Share your route and return time before leaving.",
        "Orient the map and set the bearing to a landmark.",
        "Count distance and check each landmark as you walk.",
        "Carry water and weather protection.",
        "Stop and recheck when the map and ground do not match.",
    ],
)

GUIDES["navigation-pace-distance"] = (
    [
        "A pace count turns your own steps into a rough distance. Measure a known line, walk it normally and count your paces twice. Write down your own number, because each person's step length is different.",
        "Use the map scale to compare map length with real distance, then check your progress against landmarks. Pace counting is a clue, not a promise: rough or steep ground changes step length, so stop when the ground does not match the map.",
    ],
    [
        ("pace count", "The number of steps you take over a known distance, used to estimate how far you have walked."),
        ("map scale", "The ratio that shows how a measured length on the map relates to real distance on the ground."),
        ("calibrate", "Measure your own pace count on a known line before you use it on a walk."),
    ],
    [
        ("What is a pace count used for on a walk?", "Estimating how far you have walked by counting your steps over a known distance."),
        ("How do you find your own pace count?", "Measure a known distance, walk it normally and count your paces twice, then write the average."),
        ("What does a map scale tell you?", "How a measured length on the map relates to real distance on the ground."),
        ("What should you do when your paced distance does not match the map?", "Stop and check your position, then turn back before dark if you cannot match landmarks."),
    ],
    (
        "You calibrated your pace count on a flat path, but now you are on a rough uphill trail and the distance feels wrong. What do you do?",
        "Stop at the next clear landmark, recheck your position on the map and adjust your estimate for the rough ground before walking on.",
        "Pace length changes on slopes and rough ground. Landmarks are a firmer check than counting alone.",
    ),
    [
        "Using someone else's pace count without measuring your own.",
        "Ignoring the map scale and guessing distance from the map.",
        "Counting paces on rough ground without checking landmarks.",
    ],
    [
        "Measure a known line and count your paces twice.",
        "Write your own average pace count.",
        "Use the map scale and check landmarks as you walk.",
        "Practice on simple local paths with a partner.",
        "Stop and recheck when landmarks do not match.",
    ],
)

GUIDES["radio-basics"] = (
    [
        "Radio works best when you listen first. Before you transmit, learn the channel plan, the license rules for your radio and the calls used by local nets. Then wait for a gap or an invitation, give your call sign and keep the message short.",
        "Emergency channels stay clear for real emergencies. Never use them for routine chat. If you do not know the frequency or the license rules, stop and ask a qualified operator or check the local rules first.",
    ],
    [
        ("call sign", "The short name or letters you use to identify yourself on the radio."),
        ("net", "A planned radio gathering where a net controller guides check-ins and messages."),
        ("channel plan", "A written list of which channels or frequencies a radio group uses for each purpose."),
        ("emergency traffic", "Urgent messages about danger to life or property, which always come first on the air."),
    ],
    [
        ("You turn on a handheld radio and hear a net in progress. What do you do?", "Listen first and wait for net control to invite check-ins."),
        ("What makes a radio check-in useful?", "A clear call sign, a short message and a wait for an acknowledgment."),
        ("Can you use an emergency channel for routine chat when it sounds quiet?", "No. Keep emergency channels clear for real emergencies at all times."),
        ("What should you do before using a frequency you do not know?", "Check the local licensing rules or ask a qualified operator before you transmit."),
    ],
    (
        "You hear a local net on your handheld and want to join. What is the polite and safe way to check in?",
        "Listen until net control asks for check-ins, then give your call sign, a short message and confirm that it was heard.",
        "Listening first keeps the channel orderly. A short call sign and message make your check-in easy to understand.",
    ),
    [
        "Talking over other operators without listening.",
        "Using an emergency channel for routine chat.",
        "Transmitting on a frequency before checking license rules.",
    ],
    [
        "Learn the local channel plan and license rules.",
        "Listen before you transmit.",
        "Wait for an invitation or a clear gap.",
        "Give your call sign and a short message.",
        "Keep emergency channels and emergency traffic clear.",
    ],
)

GUIDES["navigation-terrain-offline-maps"] = (
    [
        "A topographic map uses contour lines to show the shape and steepness of the land. Lines close together mean a steep slope. Lines far apart mean gentle ground. Read the contours before you walk so you can picture hills, valleys and creek beds on the route.",
        "A phone map can die or lose signal, so carry a paper map and compass as a backup. Plan a route that avoids steep edges and flood channels, tell someone your plan and turn back when visibility drops or the ground becomes steep.",
    ],
    [
        ("contour lines", "Lines on a topographic map that join points of equal height and show the shape of the land."),
        ("topographic map", "A map that shows land height, slopes, valleys and water features."),
        ("flood channel", "A low gully or creek bed where water gathers and can rise fast."),
        ("offline backup", "A paper map and compass that work without power or signal."),
    ],
    [
        ("What do contour lines on a topographic map show?", "The shape and steepness of the land."),
        ("What does a paper map give you when a phone battery dies?", "A backup route and terrain view that needs no battery or signal."),
        ("In what order do you plan a route with terrain in mind?", "Check the forecast and pack a paper map and compass, read the contour lines for steep slopes and valleys, then plan a route away from steep edges and flood channels."),
        ("What do closely spaced contour lines on a map mean?", "A steep slope."),
    ],
    (
        "Your planned loop crosses a creek and a steep, tightly contoured hillside. It has rained all week. What do you do?",
        "Choose a gentler route away from the steep slope and flood channel, or postpone the walk and tell your contact.",
        "Wet ground makes steep edges and low creek beds more dangerous. Contours and a paper map help you pick a safer line before you go.",
    ),
    [
        "Trusting a phone map as the only plan.",
        "Walking into a flood channel or along a steep edge.",
        "Continuing when low cloud or darkness cuts visibility.",
    ],
    [
        "Read contour lines to find steep and gentle ground.",
        "Pack a paper map and compass as a backup.",
        "Plan a route away from cliffs and flood channels.",
        "Check the forecast and tell someone your plan.",
        "Turn back when visibility drops or the ground becomes steep.",
    ],
)

GUIDES["navigation-route-drill"] = (
    [
        "A route drill turns planning into a safe habit. Choose a short, well-marked local path, check the forecast and write the start point, checkpoints, turn-back time and the person who has a copy of the plan.",
        "Walk with a partner and check landmarks as you go. When the turn-back time arrives, turn back by the planned route even if you are close to the end. If weather, injury or fading light becomes a risk, stop and call for help.",
    ],
    [
        ("checkpoint", "A clear landmark on your route where you can confirm you are in the right place."),
        ("turn-back time", "The time you agree to stop and return, set before the walk starts."),
        ("route plan", "A written note with the start, checkpoints, return time and a contact who holds a copy."),
        ("Ten Essentials", "The core items for outdoor trips, including navigation, water, light, warmth and first aid."),
    ],
    [
        ("Which item belongs in a plan before a local walk?", "The start point, checkpoints, turn-back time and who has a copy of the plan."),
        ("Why set a turn-back time before a walk?", "It makes you return before dark or bad weather instead of pushing on."),
        ("In what order do you run a short route drill?", "Check the forecast and choose a safe marked path, write checkpoints and a turn-back time and share the plan, then walk the route, check landmarks and return by the turn-back time."),
        ("At your turn-back time you are only halfway around the loop. What do you do?", "Turn back by the planned route and tell your contact that you are returning."),
    ],
    (
        "It is 30 minutes before your turn-back time, and your partner wants to finish the loop. What do you do?",
        "Turn back at the turn-back time by the planned route and update your contact.",
        "The turn-back time is a safety margin for weather, injury or fading light. Finishing late is how a short walk becomes an emergency.",
    ),
    [
        "Walking without sharing a route plan or return time.",
        "Ignoring the turn-back time to finish the loop.",
        "Choosing an unmarked path or walking alone without a check-in.",
    ],
    [
        "Check the forecast and choose a marked local path.",
        "Write checkpoints and a turn-back time.",
        "Share the plan and carry the Ten Essentials.",
        "Walk with a partner and check landmarks.",
        "Turn back on time and call for help if weather, injury or light becomes a risk.",
    ],
)

GUIDES["toolcraft-care"] = (
    [
        "Tools last longer when you clean and dry them after use. Moisture causes rust and a dull edge makes a tool slip. Remove soil, dry the metal, then inspect, sharpen or oil only where needed.",
        "Oil a pivot with a few drops to stop rust and keep it moving. Store tools dry with the edges protected and off the floor. A cracked handle, loose head or badly damaged tool is retired or repaired by a qualified person, never used as-is.",
    ],
    [
        ("rust", "Iron or steel corrosion that weakens a tool and makes it stiff or rough."),
        ("pivot", "The joint where two tool parts move, such as the hinge on pliers or shears."),
        ("edge protection", "A guard or sheath that keeps a sharp edge from cutting people or other tools."),
    ],
    [
        ("What should you do first when putting tools away?", "Remove soil and moisture, then dry them."),
        ("In what order do you care for a hand tool after use?", "Clean off dirt and moisture, inspect and sharpen or oil if needed, then store it dry with the edge protected."),
        ("What do a few drops of oil on a tool pivot do?", "They help prevent rust and keep the joint moving freely."),
        ("Why store tools dry and off the floor?", "Damp floors cause rust and weak parts, and dry storage keeps tools usable."),
    ],
    (
        "A garden hoe is dull and has light rust on the blade, but the handle is sound. What do you do?",
        "Clean and dry the blade, remove light rust by hand, sharpen the sound edge with steady strokes and store it dry with the edge covered.",
        "A dull, rusty edge is hard to use and more likely to slip. A sound tool can be restored with simple care.",
    ),
    [
        "Storing damp tools on a concrete floor.",
        "Using a tool with a cracked handle or loose head.",
        "Sharpening a chipped or cracked edge yourself.",
    ],
    [
        "Clean and dry every tool after use.",
        "Inspect handles, heads and edges.",
        "Sharpen sound edges and oil pivots where needed.",
        "Store tools dry and off the floor with edges protected.",
        "Replace or get qualified repair for cracked or loose tools.",
    ],
)

GUIDES["radio-weather-alerts"] = (
    [
        "NOAA Weather Radio broadcasts official forecasts and alerts from the National Weather Service. A battery or hand-crank radio can still receive alerts when power and phone networks fail. Keep spare batteries with the radio and check it before storm season.",
        "Treat a severe weather warning as an emergency. Stop outdoor work, move to a safe building and keep listening for updates. Follow official alerts and local emergency instructions before any outdoor plan.",
    ],
    [
        ("NOAA Weather Radio", "A radio service that broadcasts official weather forecasts and alerts for a local area."),
        ("alert tone", "The special sound a weather radio makes before an official warning message."),
        ("severe thunderstorm warning", "An official alert that severe weather is happening or about to happen in your area."),
    ],
    [
        ("What is NOAA Weather Radio for?", "Official weather forecasts and alerts broadcast by the National Weather Service."),
        ("Can a battery or hand-crank weather radio still work when power is out?", "Yes. It can receive official alerts when power and phone networks fail."),
        ("In what order do you use a weather radio before a storm?", "Check the forecast and local alerts, keep spare batteries with the radio, then listen for updates and move to safety if a warning comes."),
        ("What do you do when a weather radio gives a severe thunderstorm warning for your area?", "Stop outdoor work, move to a safe building and keep listening for updates."),
    ],
    (
        "Your weather radio sounds an alert tone and names your county in a severe thunderstorm warning. What do you do?",
        "Stop what you are doing outdoors, move into a substantial building and keep the radio on for updates.",
        "An alert tone means an official warning for your area. Acting at once gives you time to reach safe shelter.",
    ),
    [
        "Leaving the weather radio off or without spare batteries.",
        "Finishing outdoor work while a severe warning is active.",
        "Ignoring an alert for your area because the sky looks calm.",
    ],
    [
        "Keep a working weather radio with spare batteries or a hand crank.",
        "Learn the alert tone and the station for your area.",
        "Check the forecast and alerts before outdoor plans.",
        "Move to a safe building when a warning sounds.",
        "Keep listening for official updates.",
    ],
)

GUIDES["radio-licensing-channels"] = (
    [
        "Many radio services need a license because frequencies are shared and limited. A license keeps users fair, reduces interference and follows local law. Check the rules for your radio and your area before you transmit on any channel.",
        "A channel plan lists which channels a group uses for each purpose. Keep emergency channels clear for real emergencies and never use them for routine chat. If you are not sure a channel is allowed, listen or ask a qualified operator instead of transmitting.",
    ],
    [
        ("license", "Permission from a radio authority to use a service or frequency under set rules."),
        ("channel plan", "A written list of the channels or frequencies a group uses for each purpose."),
        ("interference", "Unwanted signals that disrupt other radio users."),
        ("license-free band", "A set of channels that local rules allow without a license, within fixed limits."),
    ],
    [
        ("Why do many radio services require a license?", "To share limited frequencies fairly, reduce interference and follow local law."),
        ("May you use an emergency channel for routine chat when it sounds quiet?", "No. Keep emergency channels clear for real emergencies."),
        ("In what order do you prepare a local channel plan?", "Check local licensing rules for your radio, write the agreed local channels and their uses, then listen first and keep emergency channels clear."),
        ("What is the safest first move before testing a handheld radio on a local channel?", "Find the license-free channel plan for your area and listen before transmitting."),
    ],
    (
        "A friend gives you a handheld radio and says to try any channel you like. What do you do?",
        "Check the local licensing rules and the channel plan for the radio first, then listen before you transmit on an allowed channel.",
        "Transmitting on the wrong channel can break the law and block other users. A short check of the rules prevents both.",
    ),
    [
        "Transmitting on an unknown channel without checking rules.",
        "Using emergency channels for routine messages.",
        "Assuming a radio is license-free because it is small.",
    ],
    [
        "Check the license rules for your radio and area.",
        "Write allowed channels and what each is for.",
        "Listen before transmitting.",
        "Keep emergency channels clear.",
        "Ask a qualified operator before using any channel you do not know.",
    ],
)

GUIDES["radio-net-practice"] = (
    [
        "A radio net is a planned check-in on a set channel, guided by a net controller. Listen for the controller and wait for your turn. A good check-in has your call sign, a short clear message and a wait for an acknowledgment before you clear the channel.",
        "Keep the message brief and in plain words. If net control asks you to wait or emergency traffic comes on the air, stop transmitting at once. Local licensing rules and the controller's instructions always apply.",
    ],
    [
        ("net controller", "The operator who leads a radio net, calls for check-ins and keeps traffic orderly."),
        ("check-in", "A short call where you give your call sign, a brief message and wait for an acknowledgment."),
        ("acknowledgment", "A reply that confirms your message was heard and understood."),
        ("clear the channel", "Say that you are finished and leave the channel free for others."),
    ],
    [
        ("What should a radio net check-in include?", "Your call sign, a short clear message and a wait for an acknowledgment."),
        ("Why does listening for the net controller before speaking help?", "It keeps the channel orderly and lets urgent messages get through."),
        ("In what order do you make a net check-in?", "Listen to the net and wait for your turn, give your call sign and a short message, then confirm the message was received and clear the channel."),
        ("What do you do when your message is urgent but not life-threatening and net control asks for check-ins?", "Wait for your turn, give your call sign, state the message briefly and confirm it was received."),
    ],
    (
        "You join a net with a message that a road is closed. Other stations are still checking in. What do you do?",
        "Wait for net control to call your turn, then give your call sign, say the road is closed in one short sentence and confirm it was heard.",
        "Net control keeps the channel orderly. A brief message in your turn gets the information through without blocking others.",
    ),
    [
        "Talking over other stations without waiting for your turn.",
        "Leaving out your call sign or rambling.",
        "Continuing when net control asks for the channel to stay clear.",
    ],
    [
        "Listen first and wait for net control.",
        "Give your call sign and a short message.",
        "Wait for an acknowledgment before clearing.",
        "Follow the controller's instructions and licensing rules.",
        "Stop transmitting when emergency traffic is on the air.",
    ],
)

GUIDES["toolcraft-choosing-tools"] = (
    [
        "Choose a tool by the job and the fastener or material. A wrench or socket must fit the bolt flats snugly, and a screwdriver tip must match the screw head. Check handles, heads and edges for cracks or looseness before you apply force.",
        "Wear eye protection when cutting, hammering or using tools under tension. Secure the work and keep cut strokes away from your body. If a tool slips, does not fit or is damaged, stop and get the correct tool instead of forcing it.",
    ],
    [
        ("fit", "How closely a tool matches the fastener or material, such as a snug wrench on a hex bolt."),
        ("burr", "A rough raised edge of metal on a tool or part that can cut you or cause a slip."),
        ("leverage", "Extra turning force from a longer handle, which can overload a small fastener."),
    ],
    [
        ("Which change is safest when a hex bolt head keeps slipping?", "Use the wrench or socket that fits the bolt flats snugly."),
        ("Can a cracked handle be used for one quick job if it still turns a bolt?", "No. A cracked handle can fail under force. Replace or repair the tool first."),
        ("In what order do you choose and use a hand tool on a stubborn bolt?", "Name the job and fastener, choose a snug tool and inspect it for damage, then wear eye protection and apply steady force away from your body."),
        ("What is the best move when you cannot find the right size screwdriver?", "Find the correct size or a rated replacement; do not force a wrong tip that chews the screw."),
    ],
    (
        "The only screwdriver you can find is slightly too small and slips in the screw head. What do you do?",
        "Stop and find the correct size screwdriver so the tip fits the head fully. Forcing the wrong tip damages the screw and can slip into your hand.",
        "A poor fit is how tools slip. The right size is faster and safer than forcing a tool.",
    ),
    [
        "Forcing a tool that does not fit the fastener.",
        "Using a cracked or loose-handled tool.",
        "Using a tool beyond the size or material it was made for.",
    ],
    [
        "Name the job and the fastener or material first.",
        "Choose a tool that fits snugly.",
        "Inspect the handle, head and edge for damage.",
        "Wear eye protection and secure the work.",
        "Stop and get the correct tool rather than forcing one that slips.",
    ],
)

GUIDES["toolcraft-sharpening-edges"] = (
    [
        "A sharpened edge has a bevel, the angled surface that slopes down to the cutting edge. To sharpen a sound, dull edge, clean and secure the tool, then draw the edge across a whetstone or file at the maker's angle with steady strokes.",
        "Wear eye and hand protection and keep fingers behind the edge. Test the edge by eye or on scrap material, never by running a finger along it. Stop for a chipped or cracked blade, a cracked stone or any power sharpener; those need a qualified person or replacement.",
    ],
    [
        ("bevel", "The angled surface that slopes down to a cutting edge."),
        ("whetstone", "A stone used by hand to sharpen a blade at a steady angle."),
        ("burr", "A thin rough edge left after sharpening that shows the edge is ready."),
    ],
    [
        ("What is a bevel on a sharpened edge?", "The angled surface that slopes down to the cutting edge."),
        ("Is it safe to test a sharpened blade by running a finger along the edge?", "No. Test it by eye or on scrap material instead."),
        ("In what order do you sharpen a dull hoe blade by hand?", "Clean and dry the tool and secure it, draw the edge across the whetstone at the maker's angle, then wipe the blade and test on scrap material."),
        ("What is the safest choice for a kitchen knife with a deep chip in the blade?", "Set it aside for a qualified person or replace it. Practice sharpening only on sound, dull edges."),
    ],
    (
        "You pick up a rusty sickle to sharpen for the garden. The blade has a deep chip near the handle. What do you do?",
        "Do not sharpen it. Set it aside for a qualified person or replace it, and practice on a sound, dull garden tool instead.",
        "A chipped or cracked edge can break while you work. Sharpening a sound edge is safe practice; repairing a damaged one is a specialist job.",
    ),
    [
        "Testing a sharp edge with a finger.",
        "Sharpening a chipped or cracked blade yourself.",
        "Using a cracked stone or power sharpener without training.",
    ],
    [
        "Wear eye and hand protection.",
        "Clean and secure the tool before sharpening.",
        "Use steady strokes at the maker's angle.",
        "Test the edge by eye or on scrap material.",
        "Stop for chips, cracks, power sharpeners or an edge that will not stop bleeding.",
    ],
)

GUIDES["toolcraft-workshop-storage"] = (
    [
        "A dry, labeled tool wall protects tools from rust and keeps edges out of the way. Choose a dry spot away from water and damp floors. Fix a rack or shelf at a safe height, hang heavy tools low and give every tool a labeled place.",
        "Lift heavy racks with help and use a safe step stool. Keep sharp edges pointed down or covered and keep paths clear. Stop and fix unstable shelves or exposed sharp items before you use the space, and get help for heavy shelf mounting.",
    ],
    [
        ("tool wall", "A dry wall or shelf area where tools hang or sit in labeled places."),
        ("dry storage", "A place away from water, damp floors and leaks where steel will not rust."),
        ("load limit", "The most weight a shelf or rack is safe to hold."),
    ],
    [
        ("Which storage choice best protects a steel chisel from rust?", "Hang it dry with the edge covered and off the damp floor."),
        ("Does labeling tool storage spots help return tools to the right place?", "Yes. Clear labels make it fast to put each tool back and spot one that is missing."),
        ("In what order do you set up a tool wall?", "Sort tools by type and check each for damage, choose a dry spot and fix a rack or shelves at a safe height, then hang or place tools with edges protected and add labels."),
        ("What do you do when a rack is too heavy for one person to lift?", "Ask a helper to lift it and use a safe step stool, or choose a smaller rack."),
    ],
    (
        "You want to mount a heavy board rack alone on a wall above a damp floor. What do you do?",
        "Choose a dry spot lower down, ask a helper to lift the rack and fix it securely below its load limit. Keep sharp edges covered.",
        "Heavy boards and damp walls cause falls and rust. A helper and a dry, low spot make the storage safe and useful.",
    ),
    [
        "Storing tools on a damp floor or against a wet wall.",
        "Overloading shelves or racks beyond their limit.",
        "Leaving sharp edges uncovered within reach of children.",
    ],
    [
        "Choose a dry spot away from water and damp floors.",
        "Fix racks at a safe height within their load limit.",
        "Label a place for every tool.",
        "Store sharp edges covered or pointed down.",
        "Lift heavy racks with help and fix unstable shelves before use.",
    ],
)

GUIDES["animal-care-basics"] = (
    [
        "Every animal needs clean water, species-appropriate food, safe shelter and calm, predictable handling. Check these daily, along with how the animal is moving, eating and behaving. Follow the owner's routine and note anything that looks different.",
        "Sick or scared animals can bite or kick, so use a barrier and move slowly. Call a veterinarian for injury, poisoning, breathing trouble or a sudden change in behavior. Do not guess at food, medicine or handling for an animal you do not know.",
    ],
    [
        ("species-appropriate food", "Feed made for the animal's kind, such as layer feed for hens or complete food for a dog."),
        ("handling", "Moving or touching an animal calmly and safely for both of you."),
        ("biosecurity", "Simple steps that stop germs from spreading between animals and people."),
    ],
    [
        ("What should be checked daily for every animal?", "Fresh water, appropriate food, shelter and how the animal is behaving."),
        ("In what order do you do animal care checks?", "Check water and food, observe behavior and shelter, then follow the owner's routine and note problems."),
        ("Should a sick or scared animal be handled quickly with bare hands?", "No. Use caution and a barrier, and call the owner or veterinarian for advice."),
        ("What do you do when a chicken stops eating and stands alone with ruffled feathers?", "Keep it safe and warm, provide water and call the owner or a veterinarian for advice."),
    ],
    (
        "A hen stands alone with ruffled feathers and will not eat. What do you do?",
        "Keep her apart in a safe, warm place with clean water, and call the owner or a veterinarian for advice.",
        "Not eating and standing apart are warning signs of illness. Early advice and separation protect the group.",
    ),
    [
        "Giving human medicine or guessing a dose for an animal.",
        "Rushing to grab a scared or sick animal with bare hands.",
        "Feeding the wrong food or leaving dirty water.",
    ],
    [
        "Check clean water, species-appropriate food, shelter and behavior daily.",
        "Use calm, predictable handling and a barrier for sick or scared animals.",
        "Follow the owner's routine and keep a vet number handy.",
        "Call a veterinarian for injury, poisoning, breathing trouble or behavior change.",
        "Ask the owner or a veterinarian for the right food amount and medicine dose.",
    ],
)

GUIDES["animal-care-water-feed"] = (
    [
        "A daily animal routine gives fresh clean water and the correct species-appropriate food at steady times. Measure the amount for each animal, check how it behaves and note anything unusual in a log. Keep feed dry, sealed and free of pests.",
        "Ask the owner or veterinarian for amounts, timing and medicine rules. Never give human medicine to an animal. Wash your hands after handling animals or feed, and call for help if an animal stops eating, drinks far less or seems weak.",
    ],
    [
        ("daily routine", "The set times each day for clean water, food and a quick behavior check."),
        ("portion", "The measured amount of food an animal should get at one meal or in one day."),
        ("care log", "A written record of water, food and behavior notes for each day."),
    ],
    [
        ("What belongs in a daily animal routine?", "Fresh clean water, the correct species-appropriate food and a quick check of behavior."),
        ("Can human medicine be given to a dog or chicken by guessing a small amount?", "No. Never give human medicine to an animal. Ask a veterinarian."),
        ("In what order do you complete a daily feeding routine?", "Check and refill clean water, measure the correct food for each animal, then wash hands and note anything unusual."),
        ("What is the best step when a dog is tired and will not eat breakfast?", "Note what you see, keep clean water available and call the owner or a veterinarian."),
    ],
    (
        "The dog will not eat breakfast and seems tired. Your neighbor says to give it half a human pain pill. What do you do?",
        "Do not give human medicine. Note the signs, keep clean water available and call the owner or a veterinarian.",
        "Human medicine can poison an animal, and the dose depends on species and weight. A vet decides what is safe.",
    ),
    [
        "Giving human medicine or guessing a dose.",
        "Leaving wet, moldy or pest-damaged feed in the bowl.",
        "Skipping hand washing after handling animals or feed.",
    ],
    [
        "Refill clean water daily.",
        "Measure the correct species-appropriate food.",
        "Store feed dry, sealed and pest-free.",
        "Wash hands after handling animals or feed.",
        "Note changes and call the owner or veterinarian if an animal stops eating or drinking.",
    ],
)

GUIDES["animal-care-health-observation"] = (
    [
        "Watch appetite, drinking, breathing, movement and behavior every day. Small changes can be the first sign of illness. Keep new or sick animals apart from healthy ones, use gloves for sick animals and record what you see from a safe distance.",
        "Call a veterinarian for breathing trouble, sudden weakness, injury, poisoning or not eating. Give a scared animal space, dim light and a barrier instead of cornering it. Never give human medicine or guess doses; get veterinary advice first.",
    ],
    [
        ("observation log", "A short daily record of eating, drinking, breathing, movement and behavior."),
        ("isolation", "Keeping a sick or new animal in a separate clean space away from healthy animals."),
        ("discharge", "Fluid or mucus from the eyes, nose or mouth that can be a sign of illness."),
    ],
    [
        ("Which sign most clearly needs a veterinarian for a pet or poultry?", "Breathing trouble, sudden weakness or not eating."),
        ("Does keeping a new or sick animal apart from healthy ones help stop germs spreading?", "Yes. Isolation limits contact and slows the spread of disease."),
        ("In what order do you observe and respond to an illness in a group?", "Watch eating, drinking, breathing and movement, move a sick animal to a separate clean space if safe, then call the owner or veterinarian and wash your hands."),
        ("What is the safest way to observe a scared rooster cornered in a small pen?", "Give it space, dim the light and call the owner or veterinarian for advice before handling."),
    ],
    (
        "One hen looks fluffed up and is breathing with its beak open. What do you do?",
        "Keep it apart from the others in a quiet clean space, use gloves, watch its breathing and call the owner or veterinarian for advice.",
        "Breathing trouble is a warning sign, and separation protects the healthy birds while you get advice.",
    ),
    [
        "Ignoring a change in appetite or breathing for a day.",
        "Cornering or grabbing a scared animal with bare hands.",
        "Giving human medicine or guessing a veterinary dose.",
    ],
    [
        "Watch eating, drinking, breathing and movement daily from a safe distance.",
        "Write one normal note and one thing to watch.",
        "Use gloves and keep sick or new animals apart.",
        "Wash hands and change clothes or footwear when needed.",
        "Call a veterinarian for breathing trouble, weakness, injury or not eating.",
    ],
)

GUIDES["animal-care-disaster-plan"] = (
    [
        "An animal disaster plan lists each animal with its carrier or leash, food, water and a copy of health records. Not every public shelter accepts pets, so find a safe backup place for animals that cannot come with you. Keep supplies where you can grab them fast.",
        "Pack a small grab bag and practice one calm carry or leash drill with each animal. When a warning comes, take the packed supplies and use the planned backup place. Never enter a hazard to reach an animal; call emergency services for danger to life and follow official evacuation orders.",
    ],
    [
        ("carrier", "A secure pet box or crate that an animal can travel in safely."),
        ("grab bag", "A small packed bag with carriers, food, water and records ready to leave fast."),
        ("backup place", "A safe place that accepts animals if a public shelter does not."),
        ("health records", "Papers that show each animal's vaccinations, medicines and vet contacts."),
    ],
    [
        ("Which item belongs in an animal disaster plan?", "A carrier or leash, food and water, and a copy of health records."),
        ("Do all public shelters accept pets?", "No. Find a backup place for animals that cannot come with you."),
        ("In what order do you build an animal disaster plan?", "List each animal, its carrier, food and records, find a safe place for animals that cannot come with you, then pack a grab bag and practice one short carry or leash drill."),
        ("The storm is close and you have two minutes to leave. What is the safest animal move?", "Take the packed carrier, food, water and health records, and use the planned backup place."),
    ],
    (
        "A wildfire warning arrives and you have two minutes to leave. The cat carrier is packed, but the cat hides under the bed. What do you do?",
        "Use the planned backup place or ask for help, and never stay or re-enter a burning area to chase the cat. Leave when officials order and call emergency services for danger to life.",
        "No one should stay in a fire for an animal. A calm drill and a planned backup place make leaving fast safer for everyone.",
    ),
    [
        "Having no carrier or backup place for animals.",
        "Entering a hazard or ignoring an evacuation order for an animal.",
        "Forgetting food, water or health records in the grab bag.",
    ],
    [
        "List each animal with carrier, food and records.",
        "Find a backup place that accepts animals.",
        "Pack a grab bag with supplies ready to go.",
        "Practice one calm carry or leash drill.",
        "Follow official evacuation orders and never enter a hazard for an animal.",
    ],
)

GUIDES["textiles-mending"] = (
    [
        "Mending extends the life of clothes, bags and gear. Match thread and patch material to the fabric, then pin the patch over the tear. Small even stitches hold better than long loose ones and keep the fabric from bunching.",
        "Work in good light and keep needles, pins and scissors away from fingers and in a closed container when done. A repair to a safety strap or load-bearing gear is a stop line: replace the item or get a qualified repair instead.",
    ],
    [
        ("mend", "Repair a tear or hole in fabric with stitches or a patch."),
        ("patch", "A piece of fabric sewn over a tear to cover and strengthen it."),
        ("matching thread", "Thread of a weight and fiber that suits the fabric so the seam holds."),
        ("safety strap", "A strap that carries a person or a heavy load, such as a harness or climbing sling."),
    ],
    [
        ("What makes a hand repair strong?", "Small even stitches with thread matched to the fabric."),
        ("In what order do you mend a tear with a patch?", "Turn the fabric and line up the patch, pin it in place, then sew small stitches and check the hold."),
        ("Should a tarp patch be thick and stiff enough to tear the tarp when folded?", "No. A patch should be flexible and slightly larger than the tear."),
        ("What do you use to sew a tidy mend that matches the fabric?", "A needle and thread matched to the fabric weight and type."),
    ],
    (
        "A jacket pocket has a four-centimeter tear. You have only thick upholstery thread and a stiff patch. What do you do?",
        "Choose lighter thread and a flexible patch that suits the jacket fabric, pin it over the tear and sew small even stitches.",
        "A stiff patch and heavy thread can pull through light cloth. Matching materials gives a repair that lasts.",
    ),
    [
        "Using thick thread and a stiff patch on thin cloth.",
        "Leaving pins and needles loose on a chair or table.",
        "Trusting a home mend for a safety strap or load-bearing gear.",
    ],
    [
        "Match thread and patch to the fabric.",
        "Pin the repair before sewing.",
        "Sew small even stitches and check the hold.",
        "Keep sharps in a closed container and use good light.",
        "Replace the item or get qualified repair for safety straps and load-bearing gear.",
    ],
)

GUIDES["textiles-basic-stitches"] = (
    [
        "Two hand stitches cover most small repairs. A running stitch is a quick line of small stitches used for light holds and basting. A backstitch goes back and forth through the fabric and makes a strong seam that holds under more use.",
        "To reattach a button, thread the needle, knot the end and sew through the button holes and fabric several times. Wind the thread around the stitches under the button and knot to secure it. Keep needles, pins and scissors away from fingers and store them in a closed container.",
    ],
    [
        ("running stitch", "A quick line of small stitches used for light holds and basting."),
        ("backstitch", "A strong back-and-forth stitch used to make a seam hold."),
        ("basting", "Temporary long stitches that hold fabric in place before final sewing."),
        ("shank", "The short wrap of thread under a button that gives room for fabric layers."),
    ],
    [
        ("Which hand stitch is a strong back-and-forth stitch used for seams?", "The backstitch."),
        ("What is a running stitch used for?", "Quick lines of small stitches for light holds and basting."),
        ("In what order do you sew a button back on?", "Thread the needle and knot the end, sew through the button holes and fabric several times, then wind the thread around the stitches and knot to secure."),
        ("Why use small even stitches on a hem?", "Small even stitches hold the hem without making the fabric bunch up."),
    ],
    (
        "A shirt button is loose and the hem has opened in a short gap. Which stitch do you use for each?",
        "Use a backstitch or small even stitches for the hem and sew the button with doubled thread and a secure shank knot.",
        "The hem needs a firm stitch that will not pull out. The button needs several passes of thread and a secure knot.",
    ),
    [
        "Holding pins in your mouth while sewing.",
        "Using long loose stitches on a hem.",
        "Leaving sharp tools out where children or pets can reach them.",
    ],
    [
        "Use good light and keep sharps in a closed container.",
        "Practice one line of running stitches and one line of backstitches.",
        "Sew a button with doubled thread and a secure knot.",
        "Check the repair gently and trim loose ends.",
        "Stop for machine, leather or safety stitching that needs qualified help.",
    ],
)

GUIDES["textiles-gear-repair"] = (
    [
        "Small rips in tarps, packs and pouches can be patched at home. Clean and dry the area, cut a rounded patch slightly larger than the tear and pin it over the damage. Sew small even backstitches around the patch, then test the repair gently with a light pull or water.",
        "A home stitch is not for climbing, lifting people or any safety-critical load. Replace a load-bearing strap or get a professional repair. Keep needles and scissors away from fingers and check the repair again before each use.",
    ],
    [
        ("rounded patch", "A patch with curved corners that is slightly larger than the tear so its edges do not peel up."),
        ("backstitch", "A strong back-and-forth stitch that holds a patch under light use."),
        ("load-bearing", "A strap or part that carries a heavy or safety-critical load, such as climbing gear."),
        ("reinforcement", "Extra stitching or tape that strengthens a high-wear spot."),
    ],
    [
        ("What shape should a patch on a tarp or pack roughly be?", "A rounded patch slightly larger than the tear."),
        ("How should a repaired strap be tested before you trust it?", "With a light load only. Never use it for climbing or lifting people."),
        ("In what order do you patch a tear in a tarp or pack?", "Clean and dry the area around the tear, pin the rounded patch over it, then sew small even backstitches around the patch and test gently."),
        ("What is the safest choice when a pack strap breaks under a heavy load?", "Replace the strap or have it repaired by a professional; do not trust a home stitch for heavy or safety loads."),
    ],
    (
        "A tarp has a small tear near the corner and you have a piece of scrap tarp. What do you do?",
        "Clean and dry the area, cut a rounded patch slightly larger than the tear, pin it on and sew small even backstitches, then test with a gentle pull or water.",
        "A rounded patch resists peeling at the corners. Small even stitches hold the patch without weakening the tarp.",
    ),
    [
        "Using a home stitch on a climbing sling or lifting strap.",
        "Sewing a patch with square corners that peel up.",
        "Skipping the gentle test before using the repaired item.",
    ],
    [
        "Clean and dry the torn area first.",
        "Cut a rounded patch slightly larger than the tear.",
        "Sew small even backstitches around the patch.",
        "Test gently with a light load or water.",
        "Replace or get professional repair for climbing, lifting or safety-critical gear.",
    ],
)

GUIDES["textiles-care-and-reproofing"] = (
    [
        "Outdoor fabric gear lasts longer with the right care. Brush off loose dirt, read the manufacturer's care label and wash and dry the item as directed. Hot water or harsh detergent can damage waterproof coatings.",
        "Reproof water-resistant items only with the maker's method. Water repellent finish helps rain bead up and roll off. Work in a ventilated space, wear gloves, never mix cleaners and keep products away from children and flames. Stop and ask the maker or a qualified cleaner if a label is unclear.",
    ],
    [
        ("care label", "The maker's instructions for washing, drying and treating a fabric item."),
        ("reproofing", "Restoring a water-resistant finish with a product and method the maker specifies."),
        ("water repellent", "A finish that makes water bead up and roll off fabric."),
        ("ventilated space", "An open or outdoor area with moving air so chemical fumes do not build up."),
    ],
    [
        ("What should you read before washing or reproofing a rain jacket?", "The manufacturer's care label and instructions."),
        ("Why should you avoid mixing cleaning products?", "Mixing cleaners can make dangerous fumes. Use only what the label says in a ventilated space."),
        ("In what order do you care for outdoor fabric gear?", "Brush off loose dirt and check the care label, wash and dry as directed, then apply the maker's reproofing product in a ventilated space and store dry."),
        ("What does a water-repellent finish do on a jacket?", "It helps rain bead up and roll off the fabric."),
    ],
    (
        "A rain jacket smells musty and has lost its beading. What do you do?",
        "Read the care label, brush off dirt, wash and dry it as directed, then reproof with the maker's product in a ventilated space away from flames.",
        "Correct washing removes dirt and musty smells without damaging the coating. Reproofing restores the water-repellent finish.",
    ),
    [
        "Mixing cleaners or using an unlabeled bottle.",
        "Using proofing products in a closed room near a flame.",
        "Storing gear damp so it grows mold.",
    ],
    [
        "Brush off dirt and read the care label first.",
        "Wash and dry the item as the maker directs.",
        "Use the maker's reproofing method in a ventilated space.",
        "Wear gloves and keep products away from children and flames.",
        "Store gear clean and fully dry and ask the maker if a label is unclear.",
    ],
)
