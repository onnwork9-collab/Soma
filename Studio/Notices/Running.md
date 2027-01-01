# Running motion data

Tools/Running.json contains adapted measurements from Reginaldo K. Fukuchi, Claudiane A. Fukuchi and Marcos Duarte (2017). The data use the [Creative Commons Attribution 4.0 licence](https://creativecommons.org/licenses/by/4.0/). Keep this credit, the links and the description of changes with the data.

- [Original data, version 5](https://doi.org/10.6084/m9.figshare.4543435.v5)
- [A public dataset of running biomechanics and the effects of running speed on lower extremity kinematics and kinetics](https://doi.org/10.7717/peerj.3298)

The adaptation uses processed records RBDS004, RBDS005 and RBDS006. The file includes their links and SHA-256 hashes. It retains hip, knee and ankle angles for forward bending at 2.5, 3.5 and 4.5 metres per second. It averages the three records at 101 points per stride for each side. It uses the mean of the two end values to close each curve. The stride rates are group means from Table 4 in the paper.

Soma interpolates angles within a stride and between speeds. It rounds each stride to a whole number of frames. It offsets the left leg by half a stride and reverses the knee sign for its local axes. The test model has fixed hips and no ground contact. A match to these curves measures timing for this example. It does not establish natural movement for another person or animal.
