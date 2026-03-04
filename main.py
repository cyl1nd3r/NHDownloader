from bs4 import BeautifulSoup
from urllib.parse import urlparse
from colorama import init, Fore, Back, Style
from tqdm import tqdm
from time import sleep
import cloudscraper

import threading
import argparse
import queue
import json
import sys
import os
import re

class Downloader:
    def __init__(self):
        self.scraper = cloudscraper.create_scraper()

    def get_image_url(self, gid, pid, retry=0, silent=False):
        c = 0
        while True:
            try:
                scraper = cloudscraper.create_scraper()
                response = scraper.get(f"https://nhentai.net/g/{gid}/{pid}/")

                if response.status_code != 200:
                    raise ValueError(f"[Error] Server return with code {response.status_code}.")
        
                soup = BeautifulSoup(response.text, "html.parser")

                element = soup.find(id="image-container")

                tags = element.find_all("a")
                if len(tags) != 1:
                    raise ValueError(f"[Error] image-container contain {len(tags)} <a> tags. ({len(tags)} != 1)")
            
                a = tags[0]
                img = a.find("img")

                url = img["src"]
                if "http" not in url:
                    url = f"https:{url}"
                
                return url
            except Exception as e:
                if c < retry:
                    c += 1
                    if not silent:
                        print(f"{Fore.RED}{Style.BRIGHT}[Error] get_image_url failed. ({e}) Retrying ...")
                    sleep(1)
                else:
                    raise e


    def get_gallery_info(self, gid, retry=0, silent=False):
        c = 0
        while True:
            try:
                scraper = cloudscraper.create_scraper()
                response = scraper.get(f"https://nhentai.net/g/{gid}/")

                if response.status_code != 200:
                    raise ValueError(f"[Error] Server return with code {response.status_code}.")
                
                soup = BeautifulSoup(response.text, "html.parser")
                scripts = soup.find_all("script")

                pattern = re.compile(r'window._gallery = JSON\.parse\("(.+?)"\)')

                for script in scripts:
                    if script.string:
                        matches = pattern.findall(script.string)
                        for encoded_json_str in matches:
                            decoded_json_str = encoded_json_str.encode().decode('unicode_escape')
                            data = json.loads(decoded_json_str)
                            return data
                        
                raise ValueError("[Error] Json data not found.")
            except Exception as e:
                if c < retry:
                    c += 1
                    
                    if not silent:
                        print(f"{Fore.RED}{Style.BRIGHT}[Error] get_gallery_info failed. ({e}) Retrying ...")
                    sleep(1)
                else:
                    raise e

    def download_img(self, url: str, filename: str = ".", retry=0, silent=False):        
        c = 0
        while True:
            try:
                scraper = cloudscraper.create_scraper()
                response = scraper.get(url)

                path = urlparse(url).path
                ext = os.path.splitext(path)[1]

                if response.status_code != 200:
                    raise ValueError(f"[Error] Server return with code {response.status_code}.")

                with open(filename + ext, 'wb') as f:
                    f.write(response.content)

                return
            except Exception as e:
                if c < retry:
                    c += 1

                    if not silent:
                        print(f"{Fore.RED}{Style.BRIGHT}[ERROR] download_img failed. ({e}) Retrying ...")
                    sleep(1)
                else:
                    raise e
        
    def get_img_and_download(self, gid, pid, filename: str = ".", retry=0, silent=False):
        sleep(1.5)
        url = self.get_image_url(gid, pid, retry=retry, silent=silent)
        sleep(0.5)
        self.download_img(url, filename, retry=retry, silent=silent)
        if not silent:
            print(f"{Fore.GREEN}{Style.BRIGHT}[Info] Image {url} downloaded.")
    
    def quit(self):
        self.scraper.close()

def get_img_file_count(dir):
    files = [
        name for name in os.listdir(dir)
        if os.path.isfile(os.path.join(dir, name)) and not name.endswith('.json')
    ]
    return len(files)

def any_to_gid(str):
    str = str.strip()

    if str.isdigit():
        return int(str)
    
    pattern = r'^(?:https?://)?nhentai.net/g/(\d+)/?$'
    
    match = re.match(pattern, str)
    
    if not match:
        raise ValueError(f"[Error] Cannot find legal url in input: '{str}'")

    return int(match.group(1))

def read_download_list_from_file(filepath):
    with open(filepath, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    return [any_to_gid(line) for line in lines]

init(autoreset=True) #colorama initialisation

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    
    parser.add_argument('--savedir', type=str, help="the dir to save the imgs", default='downloads')
    parser.add_argument('--json', action='store_true', help="save json file of the gallery or not")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--file', type=str, help="url or gid list from file")
    group.add_argument('--url', type=str, help="url or gid")
    parser.add_argument('--retry', type=int, help="retry times for failed request", default=20)
    parser.add_argument('--worker', type=int, help="number of workers for download task", default=1)
    args = parser.parse_args()

    download_list = []
    try:
        if args.file:
            download_list.extend(read_download_list_from_file(args.file))
        elif args.url:
            download_list.append(any_to_gid(args.url))
    except Exception as e:
        print(f"{Fore.RED}{Style.BRIGHT}{e}")
        sys.exit(1)

    download_path = os.path.abspath(args.savedir)

    if not os.path.isdir(download_path):
        os.makedirs(download_path, exist_ok=True)

    get_gallery_info_retry = max(args.retry, 0)
    get_img_and_download_retry = max(args.retry, 0)
    worker_num = max(args.worker, 1)
    
    task_queue = queue.Queue()
    result_queue = queue.Queue()
    stop_event = threading.Event()

    d = Downloader()

    def worker(wid):
        dw = Downloader()

        try:
            while not stop_event.is_set():
                try:
                    try:
                        task_data = task_queue.get(timeout=1)
                    except queue.Empty:
                        continue

                    if task_data is None:
                        break  # terminate signal
                    gid, pid, filepath, retry = task_data

                    dw.get_img_and_download(gid, pid, filepath, retry, silent=True)

                    result_queue.put((wid, gid, pid, True))
                    task_queue.task_done()
                except Exception as e:
                    print(f"{Fore.RED}{Style.BRIGHT}[Error] Worker {wid}: {e}")
                    result_queue.put((wid, gid, pid, False))
                    task_queue.task_done()
                
                sleep(1)
        finally:
            dw.quit()
    
    worker_threads = []
    for i in range(worker_num):
        worker_thread = threading.Thread(target=worker, args=(i,), daemon=True)
        worker_thread.start()
        worker_threads.append(worker_thread)

    failed_list = []
    for gid in download_list:
        print(f"{Fore.CYAN}{Style.BRIGHT}[Info] Downloading gallery id={gid} ", end='', flush=True)
        tasks = []

        sleep(0.5)
        try:
            data = d.get_gallery_info(gid, retry=get_gallery_info_retry)
        except:
            failed_list.append(gid)
            continue

        num_pages = data['num_pages']
        if num_pages <= 0:
            raise ValueError(f"{Fore.RED}{Style.BRIGHT}[Error] gid {gid} has {num_pages} pages.")

        gallery_path = os.path.join(download_path, f"{gid}")
        if not os.path.isdir(gallery_path):
            os.makedirs(gallery_path, exist_ok=True)

        print(f" ({Style.BRIGHT}{num_pages}{Style.RESET_ALL} pages)")
        
        if args.json:
            with open(os.path.join(gallery_path, f"data.json"), 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

        if get_img_file_count(gallery_path) == num_pages:
            print(f"{Fore.YELLOW}{Style.BRIGHT}[Info] Images existed. Skipped.")
            continue

        for i in range(num_pages):
            pid = i+1
            filepath = os.path.join(gallery_path, f"{pid}")
            
            task_queue.put((gid, pid, filepath, get_img_and_download_retry))

        with tqdm(total=num_pages, desc=f"Downloading gid={gid}", unit="pic") as pbar:
            last_count = num_pages
            
            try:
                while True:
                    while not result_queue.empty():
                        try:
                            res = result_queue.get_nowait()
                            success = res[3]
                            
                            if not success:
                                print(f"\n{Fore.RED}{Style.BRIGHT}[Error] Page {res[2]} download failed after retry {get_img_and_download_retry} times.")
                                raise RuntimeError("StopSignal")
                        except queue.Empty:
                            break
                    
                    current_unfinished = task_queue.unfinished_tasks
                    completed_increment = last_count - current_unfinished
                    
                    if completed_increment > 0:
                        pbar.update(completed_increment)
                        last_count = current_unfinished
                    
                    if current_unfinished <= 0:
                        break

                    sleep(0.5)
                    
            except (KeyboardInterrupt, RuntimeError) as e:
                print(f"\n{Fore.YELLOW}{Style.BRIGHT}[Info] Interrupt detected. Terminating workers...")

                stop_event.set()
                # terminate task
                with task_queue.mutex:
                    task_queue.queue.clear()
                    task_queue.unfinished_tasks = 0
                    task_queue.all_tasks_done.notify_all()
                
                d.quit()
                sleep(2) # time for dw.quit() in workers

                print(f"{Fore.YELLOW}{Style.BRIGHT}[Info] All workers are terminated. Exiting ...")
                
                sys.exit(1)

        results = []
        while not result_queue.empty():
            results.append(result_queue.get())
        
        assert get_img_file_count(gallery_path) == num_pages, f"{Fore.RED}{Style.BRIGHT}[Error] get_file_count({gallery_path}) != {num_pages}"

    d.quit()

    print(f"{Fore.CYAN}{Style.BRIGHT}Total:   ", len(download_list))
    print(f"{Fore.GREEN}{Style.BRIGHT}Success: ", len(download_list) - len(failed_list))
    print(f"{Fore.RED}{Style.BRIGHT}Failed:  ", len(failed_list))
    print(failed_list)


        

