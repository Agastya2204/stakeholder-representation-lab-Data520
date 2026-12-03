#!/bin/bash
#SBATCH --job-name=data520-setup
#SBATCH --partition=a100-gpu
#SBATCH --qos=gpu_access
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=32G
#SBATCH --time=04:00:00
#SBATCH --output=setup-%j.log

set -e
cd ~/data520_project/rag
bash setup_rag.sh
