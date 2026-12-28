#!/usr/bin/env python3

import json
import os
from pathlib import Path
import requests
from urllib.parse import urlsplit
import shutil
import argparse

ap = argparse.ArgumentParser(
        description="Download images from the SimpleLabel server",
        epilog="Jens Dede, ComNets, Uni Bremen, 2022",
        )
ap.add_argument("-o", "--out", type=str, default="download-output", help="The data output directory")
ap.add_argument("json", help="The json file to open")
ap.add_argument("--token", default=None, help="Token to download high res images")
ap.add_argument("--server", default=None, help="Host name of the server, required with --token. The token is only sent to this host")
ap.add_argument("-s", default=0.8, type=float, help="How sure are the users about this image?")

args = vars(ap.parse_args())

json_data = None

def getClassName(class_id, class_list):
    for c in class_list:
        if int(class_id) == c["class_id"]:
            return c["class_name"]

    return "class_"+str(class_id)


with open(args["json"]) as jf:
    json_data = json.load(jf)

token = None
if args["token"]:
    token = args["token"]
    if not args["server"]:
        ap.error("--token requires --server, as the token must not be sent to a host given by the json file")

for image in json_data["images"]:
    rcv = image["relative_class_voting"]
    if not rcv:
        print("No votes, skipping")
        continue
    relevant_class = max(rcv, key=rcv.get)
    if rcv[relevant_class] < args["s"]:
        print("Voting not sure enough, skipping", rcv)
        continue

    outdir = os.path.join(args["out"], os.path.basename(getClassName(relevant_class, json_data["classes"])))
    Path(outdir).mkdir(parents=True, exist_ok=True)

    img_filename = os.path.basename(image["image_name"])

    if os.path.exists(os.path.join(outdir, img_filename)):
        print("Skipping download: File already exists")
        continue

    headers = {}
    url = image["image_url"]

    if token:
        url = image["image_url"].replace("/img/", "/original-img/")
        if urlsplit("https://" + url).netloc != args["server"]:
            print("Skipping image from another server:", url)
            continue
        headers = {'Authorization': 'Token ' + str(token)}

    # Never use http, as it would reveal the token
    res = requests.get("https://" + url, stream=True, headers=headers, timeout=60)

    if res.status_code == 200:
        with open(os.path.join(outdir, img_filename),'wb') as f:
            shutil.copyfileobj(res.raw, f)
            print('Image sucessfully Downloaded: ', img_filename)
    elif 400 <= res.status_code < 500:
        print("Invalid authentication. Please check your request. Error code: " + str(res.status_code))
        break
    else:
        print('Image Couldn\'t be retrieved. Status code: ' + str(res.status_code) )

#    res = requests.get(url, stream = True)






