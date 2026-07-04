rsync -r * /media/parmpal/Data/Codes/MyCodes/UPworkJobScrapper/
sh /home/parmpal/GitParmpal.sh
git init
git add .
git commit -m "first commit"
git branch -M main
git remote add origin git@github.com:ParmpalSinghGill/UpworkJobScrapper.git
git push -u origin main

