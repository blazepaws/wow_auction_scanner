# WoW Auction Scanner

This tool uses the Battle.Net World of Warcraft API to scan all auction houses of a region for a specific item.
This is useful to determine where you should buy an expensive slow moving item like transmog, mounts or pets.

It is not suitable for sniping because the Battle.Net API's data only updates very infrequently (roughly once per hour). It may show listings that don't exist anymore or not show more recent listings.

## Setup

0. Install python (>=3.13)
1. Set up a python virtual environment.
   ```
   python -m venv .venv
   source .venv/bin/activate
   ```
2. Create a client in the Blizzard developer portal at https://community.developer.battle.net. 
   This sets up a new application on your account that can access the API.
3. Create a .env file at the root of this project and put your client credentials in there. This way the tool acts as the application you set up in the previous step.
   ```
   BNET_API_CLIENT_SECRET=<your client secret>
   BNET_API_CLIENT_ID=<your client id>
   ```
4. Run uv to install all dependencies.
   ```
   uv sync
   ```
5. Run the app :)

## Running

You can run the tool from your terminal at the root of this project.
```
uv run wow-auction-scanner <region> <item name or item id>
```
If an item name contains spaces, make sure to put it in 'quotes'.

If you're running it for the first time this may take a minute or two.
For subsequent runs the tool tries to cache API responses.