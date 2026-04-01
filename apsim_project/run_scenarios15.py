import os
import subprocess
from multiprocessing import Pool, cpu_count
import glob
import time
import random
import signal
import psutil

scenarios_dir = "scenarios15"
apsim_docker_image = "apsimx-cli"

def check_docker_setup():
    """Verify Docker is running and image exists"""
    try:
        # Check if Docker daemon is running
        result = subprocess.run(["docker", "info"], capture_output=True, text=True)
        if result.returncode != 0:
            print("? Docker daemon is not running")
            return False
        
        # Check if APSIM image exists
        result = subprocess.run([
            "docker", "images", "-q", apsim_docker_image
        ], capture_output=True, text=True)
        
        if not result.stdout.strip():
            print(f"? Docker image '{apsim_docker_image}' not found")
            print("Please build the image first:")
            print(f"docker build -t {apsim_docker_image} .")
            return False
        
        print("? Docker setup verified")
        return True
        
    except FileNotFoundError:
        print("? Docker is not installed or not in PATH")
        return False
    except Exception as e:
        print(f"? Docker check failed: {e}")
        return False

def run_single_scenario(file_info):
    """Run a single scenario with improved error handling"""
    file, idx, total = file_info
    scenario_name = os.path.splitext(os.path.basename(file))[0]
    
    # Add random delay to prevent resource contention
    time.sleep(random.uniform(0.1, 1.0))
    
    for attempt in range(3):  # Increased retries
        try:
            # Use absolute path for volume mounting
            abs_scenarios_dir = os.path.abspath(scenarios_dir)
            
            # Run with resource limits but more reasonable settings
            cmd = [
                "docker", "run", "--rm", 
                "--memory=1g",      # Increased to 1GB
                "--cpus=1.0",       # Increased to 1 CPU
                "--network=none",   # Disable network to reduce overhead
                "-v", f"{abs_scenarios_dir}:/scenarios15",
                apsim_docker_image, 
                "run", f"/scenarios15/{os.path.basename(file)}"
            ]
            
            print(f"?? Attempt {attempt + 1} for {file}...")
            
            result = subprocess.run(
                cmd, 
                capture_output=True, 
                text=True, 
                timeout=120,  # Increased timeout
                cwd=abs_scenarios_dir  # Set working directory
            )
            
            # Check output more thoroughly
            output_db = os.path.join(scenarios_dir, f"{scenario_name}.db")
            output_csv = os.path.join(scenarios_dir, f"{scenario_name}.csv")
            
            success_indicators = [
                os.path.exists(output_db),
                os.path.exists(output_csv),
                "Simulation completed successfully" in result.stdout,
                result.returncode == 0
            ]
            
            if any(success_indicators):
                # Verify file is not empty
                if os.path.exists(output_db) and os.path.getsize(output_db) > 1024:
                    return f"? {file} ({idx}/{total})"
                elif os.path.exists(output_csv) and os.path.getsize(output_csv) > 100:
                    return f"? {file} ({idx}/{total})"
                else:
                    return f"??  {file} - Small output file ({idx}/{total})"
            else:
                # Log error details for debugging
                error_msg = ""
                if result.stderr:
                    error_msg = f"STDERR: {result.stderr[:200]}"
                elif result.stdout:
                    error_msg = f"STDOUT: {result.stdout[-200:]}"
                
                if attempt < 2:  # Not last attempt
                    sleep_time = (attempt + 1) * 3
                    print(f"?? Retry {attempt + 1} for {file} after {sleep_time}s - {error_msg}")
                    time.sleep(sleep_time)
                    continue
                else:
                    return f"? {file} - Failed: {error_msg} ({idx}/{total})"
            
        except subprocess.TimeoutExpired:
            if attempt < 2:
                print(f"? Timeout on {file}, retrying...")
                time.sleep(5)
                continue
            return f"? {file} - Timeout after retries ({idx}/{total})"
            
        except Exception as e:
            if attempt < 2:
                print(f"?? Exception on {file}: {e}, retrying...")
                time.sleep(3)
                continue
            return f"?? {file} - Exception: {str(e)[:100]} ({idx}/{total})"
    
    return f"? {file} - Failed after all retries ({idx}/{total})"

def cleanup_docker_containers():
    """Clean up any stuck Docker containers more aggressively"""
    print("?? Cleaning up Docker containers...")
    try:
        # Get all containers (running and stopped)
        result = subprocess.run([
            "docker", "ps", "-aq", "--filter", f"ancestor={apsim_docker_image}"
        ], capture_output=True, text=True)
        
        if result.stdout.strip():
            container_ids = result.stdout.strip().split('\n')
            for container_id in container_ids:
                subprocess.run([
                    "docker", "rm", "-f", container_id
                ], capture_output=True)
            print(f"? Removed {len(container_ids)} containers")
        else:
            print("? No containers to clean up")
            
    except Exception as e:
        print(f"??  Docker cleanup failed: {e}")

def check_system_resources():
    """Check if system has enough resources"""
    memory = psutil.virtual_memory()
    cpu_percent = psutil.cpu_percent(interval=1)
    
    print(f"?? System Resources:")
    print(f"   Memory: {memory.available / (1024**3):.1f}GB available")
    print(f"   CPU: {cpu_percent}% used")
    
    if memory.available < (2 * 1024**3):  # Less than 2GB available
        print("??  Low memory warning")
        return False
    return True

def run_test_scenario():
    """Run a single test scenario to verify setup"""
    test_files = glob.glob(os.path.join(scenarios_dir, "*.apsimx"))
    if not test_files:
        print("? No test files found")
        return False
    
    test_file = os.path.basename(test_files[0])
    print(f"?? Testing with {test_file}...")
    
    result = run_single_scenario((test_files[0], 1, 1))
    print(f"Test result: {result}")
    
    return "?" in result

def run_scenarios_with_recovery():
    """Run scenarios with improved recovery and monitoring"""
    
    # Pre-flight checks
    if not check_docker_setup():
        return
    
    if not check_system_resources():
        print("??  Continuing despite resource warnings...")
    
    # Initial cleanup
    cleanup_docker_containers()
    
    # Test run
    print("\n?? Running test scenario...")
    if not run_test_scenario():
        print("? Test scenario failed. Please check your setup.")
        return
    
    # Get all files
    scenarios_path = os.path.join(scenarios_dir, "*.apsimx")
    apsim_files = sorted(glob.glob(scenarios_path))
    total_files = len(apsim_files)

    if total_files == 0:
        print("? No .apsimx files found!")
        return

    print(f"\n?? Running {total_files} scenarios...")
    
    # Prepare file list
    file_info_list = [(f, i+1, total_files) for i, f in enumerate(apsim_files)]
    
    # Conservative worker count
    num_workers = min(2, cpu_count())  # Very conservative
    print(f"?? Using {num_workers} workers for stability")
    print("? Starting batch processing...\n")
    
    start_time = time.time()
    success_count = 0
    
    # Process in very small batches
    batch_size = 10
    batches = [file_info_list[i:i + batch_size] for i in range(0, total_files, batch_size)]
    
    for batch_num, batch in enumerate(batches):
        batch_start = time.time()
        
        print(f"\n?? Processing batch {batch_num + 1}/{len(batches)}")
        
        # Cleanup every 2 batches
        if batch_num > 0 and batch_num % 2 == 0:
            print("?? Periodic cleanup...")
            cleanup_docker_containers()
            time.sleep(2)
        
        # Process batch
        with Pool(processes=num_workers) as pool:
            batch_results = []
            for i, result in enumerate(pool.imap(run_single_scenario, batch)):
                batch_results.append(result)
                print(result)
                
                # Update success count
                if "?" in result:
                    success_count += 1
        
        batch_time = time.time() - batch_start
        elapsed_time = time.time() - start_time
        completed = min((batch_num + 1) * batch_size, total_files)
        estimated_remaining = (elapsed_time / completed) * (total_files - completed) if completed > 0 else 0
        
        print(f"\n?? Batch {batch_num + 1} completed in {batch_time:.1f}s")
        print(f"?? Progress: {completed}/{total_files} ({completed/total_files*100:.1f}%)")
        print(f"? Success rate: {success_count}/{completed} ({success_count/completed*100:.1f}%)")
        print(f"??  Elapsed: {elapsed_time/60:.1f}m, Estimated: {estimated_remaining/60:.1f}m remaining")
        print("-" * 50)
        
        # Longer delay between batches
        if batch_num < len(batches) - 1:  # Not the last batch
            print("?? Cooling down...")
            time.sleep(10)
    
    total_time = time.time() - start_time
    
    # Final cleanup
    cleanup_docker_containers()
    
    # Final results
    db_files = glob.glob(os.path.join(scenarios_dir, "*.db"))
    csv_files = glob.glob(os.path.join(scenarios_dir, "*.csv"))
    all_output_files = db_files + csv_files
    
    print(f"\n{'='*60}")
    print("?? FINAL RESULTS")
    print(f"{'='*60}")
    print(f"?? Total scenarios: {total_files}")
    print(f"?? Output files: {len(all_output_files)}")
    print(f"?? Success rate: {len(all_output_files)/total_files*100:.1f}%")
    print(f"??  Total time: {total_time/60:.1f} minutes")
    print(f"?? Average: {total_time/total_files:.1f} seconds per scenario")
    
    # List failed files if any
    successful_files = set([os.path.splitext(os.path.basename(f))[0] for f in all_output_files])
    all_files = set([os.path.splitext(os.path.basename(f))[0] for f in apsim_files])
    failed_files = all_files - successful_files
    
    if failed_files:
        print(f"\n? Failed files ({len(failed_files)}):")
        for f in sorted(list(failed_files))[:10]:  # Show first 10
            print(f"   - {f}")
        if len(failed_files) > 10:
            print(f"   ... and {len(failed_files) - 10} more")

if __name__ == "__main__":
    # Set up signal handling for graceful interruption
    original_sigint = signal.signal(signal.SIGINT, signal.SIG_IGN)
    
    try:
        run_scenarios_with_recovery()
    except KeyboardInterrupt:
        print("\n??  Interrupted by user")
        cleanup_docker_containers()
    finally:
        signal.signal(signal.SIGINT, original_sigint)