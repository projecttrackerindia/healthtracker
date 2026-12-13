/* Report findings on the exact part (Dec 2026). A scan, ECG, echo, angiogram or biopsy report says where something is: "fracture
   of the left distal radius", "70% narrowing of the proximal LAD", "6 mm stone in the right kidney". The server turns each such finding
   into a spot {kind, part, side, words, ...}; this file finds that part in the 3D model by its anatomical name, lights it, puts a
   marker on it and explains it in plain words. It shows what the report says, nothing more: the app never reads the scan image.
   Loaded after organs2.js; it shares body.html's globals.

   SPOT_PARTS is the one list of parts both sides use (api/spots.py reads it from this file). Each part:
   o organ (the app's organ key), v view (organ view, "heart", or "bones:<joint model>"), n plain name, re what the part is called in
   the model files (tested against a node's name and its display name; {S} is the side), s 1 when the part has a left and a right. */
const SPOT_PARTS=/*PARTS*/{
"heart":{"o":"heart","v":"heart","n":"Heart","re":"","s":0},
"lm":{"o":"heart","v":"heart","n":"Left main coronary artery","re":"CoronaryArtery_Trunk_LCA|^F_Circulatory_CoronaryArtery_Left$","s":0},
"lad":{"o":"heart","v":"heart","n":"Left anterior descending artery (LAD)","re":"CoronaryArtery_Trunk_LAD|^F_Circulatory_AnteriorDescendingArtery_Left$","s":0},
"diagonal":{"o":"heart","v":"heart","n":"Diagonal branch of the LAD","re":"DiagonalBranch_LAD|DiagonalBranchOfAnteriorDescending","s":0},
"lcx":{"o":"heart","v":"heart","n":"Left circumflex artery","re":"CircumflexBranch_LCA|^F_Circulatory_CircumflexArtery_Left$","s":0},
"om":{"o":"heart","v":"heart","n":"Obtuse marginal branch of the circumflex","re":"CircumflexBranch_LCA|^F_Circulatory_CircumflexArtery_Left$","s":0},
"rca":{"o":"heart","v":"heart","n":"Right coronary artery (RCA)","re":"CoronaryArtery_Trunk_RCA|^F_Circulatory_CoronaryArtery_Right$","s":0},
"pda":{"o":"heart","v":"heart","n":"Posterior descending artery","re":"PosteriorInterventricularBranch_RCA|PosteriorDescendingBranch","s":0},
"mitral":{"o":"heart","v":"heart","n":"Mitral valve","re":"Valve_Mitral|Mitral valve","s":0},
"aortic_valve":{"o":"heart","v":"heart","n":"Aortic valve","re":"Valve_Aortic|Aortic valve","s":0},
"tricuspid":{"o":"heart","v":"heart","n":"Tricuspid valve","re":"Valve_Tricuspid|Tricuspid valve","s":0},
"pulmonary_valve":{"o":"heart","v":"heart","n":"Pulmonary valve","re":"Valve_Pulmonary|Pulmonary valve","s":0},
"lv":{"o":"heart","v":"heart","n":"Left ventricle","re":"Heart_Wall_LeftVentricle|^Left ventricle$","s":0},
"rv":{"o":"heart","v":"heart","n":"Right ventricle","re":"Heart_Wall_RightVentricle|^Right ventricle$","s":0},
"la":{"o":"heart","v":"heart","n":"Left atrium","re":"Heart_Wall_LeftAtrium|^Left atrium","s":0},
"ra":{"o":"heart","v":"heart","n":"Right atrium","re":"Heart_Wall_RightAtrium|^Right atrium","s":0},
"septum":{"o":"heart","v":"heart","n":"Wall between the ventricles (septum)","re":"Interventricular septum|Heart_Wall_LeftVentricle","s":0},
"aorta":{"o":"heart","v":"heart","n":"Aorta","re":"^Aorta_|^Aorta|Aortic arch","s":0},
"lung":{"o":"lung","v":"lung","n":"Lung","re":"{S} (upper|middle|lower) lobe|{S}Lobe|{S}_(Upper|Middle|Lower)Lobe$|BronchopulmonarySegm\\w*_{S}$","s":1},
"rul":{"o":"lung","v":"lung","n":"Right upper lobe of the lung","re":"^Right upper lobe$|Right_UpperLobe$|(Apical|Posterior|Anterior)BronchopulmonarySegm\\w*_Right$","s":0},
"rml":{"o":"lung","v":"lung","n":"Right middle lobe of the lung","re":"^Right middle lobe$|Right_MiddleLobe$|(Lateral|Medial)BronchopulmonarySegm\\w*_Right$","s":0},
"rll":{"o":"lung","v":"lung","n":"Right lower lobe of the lung","re":"^Right lower lobe$|Right_LowerLobe$|(Superior|Basal)BronchopulmonarySegm\\w*_Right$","s":0},
"lul":{"o":"lung","v":"lung","n":"Left upper lobe of the lung","re":"^Left upper lobe$|Left_UpperLobe$|(Apical|Posterior|Anterior|Lingular)\\w*BronchopulmonarySegm\\w*_Left$","s":0},
"lingula":{"o":"lung","v":"lung","n":"Lingula (part of the left upper lobe)","re":"[Ll]ingula","s":0},
"lll":{"o":"lung","v":"lung","n":"Left lower lobe of the lung","re":"^Left lower lobe$|Left_LowerLobe$|(Superior|Basal)BronchopulmonarySegm\\w*_Left$","s":0},
"trachea":{"o":"lung","v":"lung","n":"Windpipe (trachea)","re":"Trachea","s":0},
"bronchus":{"o":"lung","v":"lung","n":"Main airway (bronchus)","re":"{S} main bronchus|MainBronchus_{S}|^F_Respiratory_\\w*Bronchus_{S}$","s":1},
"pleura":{"o":"lung","v":"lung","n":"Lining of the lung (pleura)","re":"{S} (upper|middle|lower) lobe|{S}_(Upper|Middle|Lower)Lobe$|BronchopulmonarySegm\\w*_{S}$","s":1},
"pulmonary_artery":{"o":"lung","v":"lung","n":"Lung artery (pulmonary artery)","re":"PulmonaryArtery|[Pp]ulmonary artery|Pulmonary trunk","s":0},
"kidney":{"o":"kidney","v":"kidney","n":"Kidney","re":"^{S} kidney$|Kidney_Kidney_{S}$|KidneyCapsule_{S}$|CortexOfKidney_{S}$","s":1},
"ureter":{"o":"kidney","v":"kidney","n":"Ureter (tube from kidney to bladder)","re":"^{S} ureter|Ureter_{S}$","s":1},
"adrenal":{"o":"kidney","v":"kidney","n":"Adrenal gland","re":"^{S} adrenal gland|AdrenalGland_{S}$|SuprarenalGland_{S}$","s":1},
"renal_artery":{"o":"kidney","v":"kidney","n":"Kidney artery (renal artery)","re":"^{S} renal artery|RenalArtery_{S}$","s":1},
"renal_vein":{"o":"kidney","v":"kidney","n":"Kidney vein (renal vein)","re":"^{S} renal vein|RenalVein_{S}$","s":1},
"bladder":{"o":"bladder","v":"bladder","n":"Bladder","re":"Urinary bladder|UrinaryBladder","s":0},
"prostate":{"o":"prostate","v":"prostate","n":"Prostate","re":"Prostate gland|Prostate","s":0},
"testis":{"o":"testis","v":"prostate","n":"Testis","re":"^{S} testis|Testis_{S}$","s":1},
"liver":{"o":"liver","v":"liver","n":"Liver","re":"lobe of the liver|^Caudate lobe$|_(Right|Left|Caudate|Quadrate)Lobe$|Quadrate lobe|^F_Digestive_\\w+Segment\\d?_(Left|Right)$","s":0},
"liver_right":{"o":"liver","v":"liver","n":"Right lobe of the liver","re":"Right lobe of the liver|Liver_RightLobe$|_RightLobe$|^F_Digestive_\\w+Segment\\d?_Right$","s":0},
"liver_left":{"o":"liver","v":"liver","n":"Left lobe of the liver","re":"Left lobe of the liver|Liver_LeftLobe$|_LeftLobe$|^F_Digestive_\\w+Segment\\d?_Left$","s":0},
"gallbladder":{"o":"liver","v":"liver","n":"Gallbladder","re":"Gallbladder","s":0},
"cbd":{"o":"liver","v":"liver","n":"Bile duct","re":"Hepatic duct \\(common\\)|CommonHepaticDuct|CommonBileDuct|[Bb]ile duct","s":0},
"portal_vein":{"o":"liver","v":"liver","n":"Portal vein","re":"[Pp]ortal [Vv]ein$|HepaticPortalVein|^Portal vein","s":0},
"pancreas":{"o":"pancreas","v":"pancreas","n":"Pancreas","re":"Pancreas \\(parenchyma\\)|ParenchymaOfPancreas|^(Head|Body|Neck|Tail) of pancreas$","s":0},
"pancreas_head":{"o":"pancreas","v":"pancreas","n":"Head of the pancreas","re":"^Head of pancreas$|Uncinate process|ParenchymaOfPancreas","s":0},
"pancreas_body":{"o":"pancreas","v":"pancreas","n":"Body of the pancreas","re":"^(Body|Neck) of pancreas$|ParenchymaOfPancreas","s":0},
"pancreas_tail":{"o":"pancreas","v":"pancreas","n":"Tail of the pancreas","re":"^Tail of pancreas$|ParenchymaOfPancreas","s":0},
"pancreatic_duct":{"o":"pancreas","v":"pancreas","n":"Pancreatic duct","re":"Pancreatic duct|PancreaticDuct","s":0},
"spleen":{"o":"spleen","v":"spleen","n":"Spleen","re":"^Spleen|_Spleen$","s":0},
"stomach":{"o":"stomach","v":"stomach","n":"Stomach","re":"^Stomach$|_Stomach$","s":0},
"oesophagus":{"o":"stomach","v":"stomach","n":"Food pipe (oesophagus)","re":"Oesophagus|Esophagus","s":0},
"duodenum":{"o":"stomach","v":"stomach","n":"Duodenum (start of the small intestine)","re":"^Duodenum|_Duodenum$","s":0},
"appendix":{"o":"gut","v":"gut","n":"Appendix","re":"^Appendix|_Appendix$","s":0},
"caecum":{"o":"gut","v":"gut","n":"Caecum (start of the large intestine)","re":"Caecum|Cecum|Ileoc(a)?ecal","s":0},
"colon_ascending":{"o":"gut","v":"gut","n":"Ascending colon","re":"Ascending colon|AscendingColon","s":0},
"colon_transverse":{"o":"gut","v":"gut","n":"Transverse colon","re":"^Transverse colon|TransverseColon$","s":0},
"colon_descending":{"o":"gut","v":"gut","n":"Descending colon","re":"Descending colon|DescendingColon","s":0},
"sigmoid":{"o":"gut","v":"gut","n":"Sigmoid colon","re":"Sigmoid colon|SigmoidColon|Descending colon|DescendingColon","s":0},
"rectum":{"o":"gut","v":"gut","n":"Rectum","re":"^Rectum|_Rectum$","s":0},
"small_bowel":{"o":"gut","v":"gut","n":"Small intestine","re":"Jejunum|Ileum","s":0},
"brain":{"o":"brain","v":"brain","n":"Brain","re":"","s":0},
"frontal":{"o":"brain","v":"brain","n":"Frontal lobe of the brain","re":"^{S} frontal (gyrus|lobe|pole)|^{S} precentral gyrus|FrontalGyrus\\w*_{S}$","s":1},
"parietal":{"o":"brain","v":"brain","n":"Parietal lobe of the brain","re":"^{S} (parietal|postcentral|supramarginal|angular gyrus|superior parietal)|Parietal\\w*_{S}$|PostcentralGyrus_{S}$","s":1},
"temporal":{"o":"brain","v":"brain","n":"Temporal lobe of the brain","re":"^{S} (temporal|hippocampus|parahippocampal|fusiform)|Temporal\\w*Gyrus\\w*_{S}$|Hippocampus_{S}$","s":1},
"occipital":{"o":"brain","v":"brain","n":"Occipital lobe of the brain","re":"^{S} occipital|Occipital\\w*_{S}$|Cuneus_{S}$","s":1},
"cerebellum":{"o":"brain","v":"brain","n":"Cerebellum","re":"Cerebellum|Cerebellar hemisphere|CerebellarHemisphere","s":0},
"brainstem":{"o":"brain","v":"brain","n":"Brainstem","re":"[Pp]ons|[Mm]edulla oblongata|MedullaOblongata|[Mm]idbrain","s":0},
"basal_ganglia":{"o":"brain","v":"brain","n":"Deep brain (basal ganglia)","re":"^{S} (putamen|caudate nucleus|globus pallidus|internal capsule|thalamus)|(Putamen|CaudateNucleus|GlobusPallidus|InternalCapsule|Thalamus)\\w*_{S}$","s":1},
"mca":{"o":"brain","v":"brain","n":"Middle cerebral artery","re":"^{S} (insular part of |sphenoid part of )?middle cerebral artery|(Insular|Sphenoid)PartOfMiddleCerebralArtery_{S}$|MiddleCerebralArtery_{S}$","s":1},
"aca":{"o":"brain","v":"brain","n":"Anterior cerebral artery","re":"^{S} anterior cerebral artery|AnteriorCerebralArtery_{S}$","s":1},
"pca":{"o":"brain","v":"brain","n":"Posterior cerebral artery","re":"^{S} (pre|post)communicating part of posterior cerebral artery|PartOfPosteriorCerebralArtery_{S}$|PosteriorCerebralArtery_{S}$","s":1},
"ica":{"o":"brain","v":"brain","n":"Internal carotid artery","re":"^{S} internal carotid artery|InternalCarotidArtery_{S}$","s":1},
"basilar":{"o":"brain","v":"brain","n":"Basilar artery","re":"Basilar artery|BasilarArtery","s":0},
"uterus":{"o":"uterus","v":"uterus","n":"Uterus (womb)","re":"Uterus \\(womb\\) \\((body|fundus|anterior|posterior)\\)|BodyOfUterus|FundusOfUterus|(Anterior|Posterior)WallOfUterus","s":0},
"cervix":{"o":"uterus","v":"uterus","n":"Cervix","re":"^Cervix$|_Cervix$","s":0},
"ovary":{"o":"ovary","v":"uterus","n":"Ovary","re":"^{S} ovary$|_Ovary_{S}$","s":1},
"fallopian":{"o":"ovary","v":"uterus","n":"Fallopian tube","re":"^{S} (ampulla|fimbriae|isthmus|infundibulum)|(Ampulla|Fibria|Isthmus|Infundibulum)\\w*_{S}$","s":1},
"breast":{"o":"breast","v":"breast","n":"Breast","re":"^{S} (milk glands|breast fat)|mammary_lobes_{S}$|Breast_fat_{S}$","s":1},
"thyroid":{"o":"thyroid","v":"thyroid","n":"Thyroid","re":"","s":0},
"skull":{"o":"bones","v":"bones:skull","n":"Skull","re":"ParietalBone|FrontalBone_|OccipitalBone|TemporalBone|^(Left |Right )?(parietal|frontal|occipital|temporal) bone$","s":0},
"c1":{"o":"bones","v":"bones:spine","n":"First neck bone (C1, atlas)","re":"^Bone_Atlas$|^Atlas$","s":0},
"c2":{"o":"bones","v":"bones:spine","n":"Second neck bone (C2, axis)","re":"^Bone_Axis$|^Axis$","s":0},
"c3":{"o":"bones","v":"bones:spine","n":"Neck bone C3","re":"^Bone_ThirdCervicalVertebra$|^Cervical vertebra \\(third\\)$","s":0},
"c4":{"o":"bones","v":"bones:spine","n":"Neck bone C4","re":"^Bone_FourthCervicalVertebra$|^Cervical vertebra \\(fourth\\)$","s":0},
"c5":{"o":"bones","v":"bones:spine","n":"Neck bone C5","re":"^Bone_FifthCervicalVertebra$|^Cervical vertebra \\(fifth\\)$","s":0},
"c6":{"o":"bones","v":"bones:spine","n":"Neck bone C6","re":"^Bone_SixthCervicalVertebra$|^Cervical vertebra \\(sixth\\)$","s":0},
"c7":{"o":"bones","v":"bones:spine","n":"Neck bone C7","re":"^Bone_SeventhCervicalVertebra$|^Cervical vertebra \\(seventh\\)$","s":0},
"t1":{"o":"bones","v":"bones:spine","n":"Back bone T1","re":"^Bone_FirstThoracicVertebra$","s":0},
"t2":{"o":"bones","v":"bones:spine","n":"Back bone T2","re":"^Bone_SecondThoracicVertebra$","s":0},
"t3":{"o":"bones","v":"bones:spine","n":"Back bone T3","re":"^Bone_ThirdThoracicVertebra$","s":0},
"t4":{"o":"bones","v":"bones:spine","n":"Back bone T4","re":"^Bone_FourthThoracicVertebra$","s":0},
"t5":{"o":"bones","v":"bones:spine","n":"Back bone T5","re":"^Bone_FifthThoracicVertebra$","s":0},
"t6":{"o":"bones","v":"bones:spine","n":"Back bone T6","re":"^Bone_SixthThoracicVertebra$","s":0},
"t7":{"o":"bones","v":"bones:spine","n":"Back bone T7","re":"^Bone_SeventhThoracicVertebra$","s":0},
"t8":{"o":"bones","v":"bones:spine","n":"Back bone T8","re":"^Bone_EighthThoracicVertebra$","s":0},
"t9":{"o":"bones","v":"bones:spine","n":"Back bone T9","re":"^Bone_NinthThoracicVertebra$","s":0},
"t10":{"o":"bones","v":"bones:spine","n":"Back bone T10","re":"^Bone_TenthThoracicVertebra$","s":0},
"t11":{"o":"bones","v":"bones:spine","n":"Back bone T11","re":"^Bone_EleventhThoracicVertebra$","s":0},
"t12":{"o":"bones","v":"bones:spine","n":"Back bone T12","re":"^Bone_TwelfthThoracicVertebra$","s":0},
"l1":{"o":"bones","v":"bones:spine","n":"Lower back bone L1","re":"^Bone_FirstLumbarVertebra$","s":0},
"l2":{"o":"bones","v":"bones:spine","n":"Lower back bone L2","re":"^Bone_SecondLumbarVertebra$","s":0},
"l3":{"o":"bones","v":"bones:spine","n":"Lower back bone L3","re":"^Bone_ThirdLumbarVertebra$","s":0},
"l4":{"o":"bones","v":"bones:spine","n":"Lower back bone L4","re":"^Bone_FourthLumbarVertebra$","s":0},
"l5":{"o":"bones","v":"bones:spine","n":"Lower back bone L5","re":"^Bone_FifthLumbarVertebra$","s":0},
"sacrum":{"o":"bones","v":"bones:hip","n":"Sacrum (base of the spine)","re":"^Bone_Sacrum$|^Sacrum$","s":0},
"disc_c2_c3":{"o":"bones","v":"bones:spine","n":"Disc between C2 and C3","re":"IntervertebralDiskOfAxis$","s":0},
"disc_c3_c4":{"o":"bones","v":"bones:spine","n":"Disc between C3 and C4","re":"IntervertebralDiskOfThirdCervicalVertebra$","s":0},
"disc_c4_c5":{"o":"bones","v":"bones:spine","n":"Disc between C4 and C5","re":"IntervertebralDiskOfFourthCervicalVertebra$","s":0},
"disc_c5_c6":{"o":"bones","v":"bones:spine","n":"Disc between C5 and C6","re":"IntervertebralDiskOfFifthCervicalVertebra$","s":0},
"disc_c6_c7":{"o":"bones","v":"bones:spine","n":"Disc between C6 and C7","re":"IntervertebralDiskOfSixthCervicalVertebra$","s":0},
"disc_c7_t1":{"o":"bones","v":"bones:spine","n":"Disc between C7 and T1","re":"IntervertebralDiskOfSeventhCervicalVertebra$","s":0},
"disc_t":{"o":"bones","v":"bones:spine","n":"Disc in the upper back","re":"IntervertebralDiskOf\\w*ThoracicVertebra$","s":0},
"disc_l1_l2":{"o":"bones","v":"bones:spine","n":"Disc between L1 and L2","re":"IntervertebralDiskOfFirstLumbarVertebra$","s":0},
"disc_l2_l3":{"o":"bones","v":"bones:spine","n":"Disc between L2 and L3","re":"IntervertebralDiskOfSecondLumbarVertebra$","s":0},
"disc_l3_l4":{"o":"bones","v":"bones:spine","n":"Disc between L3 and L4","re":"IntervertebralDiskOfThirdLumbarVertebra$","s":0},
"disc_l4_l5":{"o":"bones","v":"bones:spine","n":"Disc between L4 and L5","re":"IntervertebralDiskOfFourthLumbarVertebra$","s":0},
"disc_l5_s1":{"o":"bones","v":"bones:spine","n":"Disc between L5 and the sacrum (L5-S1)","re":"IntervertebralDiskOfFifthLumbarVertebra$","s":0},
"rib":{"o":"bones","v":"bones:shoulder","n":"Rib","re":"Rib_{S}$|^{S} \\w+ rib$","s":1},
"clavicle":{"o":"bones","v":"bones:shoulder","n":"Collar bone (clavicle)","re":"Clavicle_{S}$|^{S} clavicle$","s":1},
"scapula":{"o":"bones","v":"bones:shoulder","n":"Shoulder blade (scapula)","re":"Scapula_{S}$|^{S} scapula$","s":1},
"humerus":{"o":"bones","v":"bones:shoulder","n":"Upper arm bone (humerus)","re":"Humerus_{S}$|^{S} humerus$","s":1},
"shoulder_joint":{"o":"bones","v":"bones:shoulder","n":"Shoulder joint","re":"Humerus_{S}$|^{S} humerus$","s":1},
"humerus_distal":{"o":"bones","v":"bones:elbow","n":"Lower end of the upper arm bone (humerus)","re":"Humerus_{S}$|^{S} humerus$","s":1},
"radius_head":{"o":"bones","v":"bones:elbow","n":"Top of the forearm bone (radial head)","re":"Bone_Radius_{S}$|^{S} radius$","s":1},
"olecranon":{"o":"bones","v":"bones:elbow","n":"Point of the elbow (olecranon of the ulna)","re":"Bone_Ulna_{S}$|^{S} ulna$","s":1},
"radius":{"o":"bones","v":"bones:wrist","n":"Forearm bone on the thumb side (radius)","re":"Bone_Radius_{S}$|^{S} radius$","s":1},
"ulna":{"o":"bones","v":"bones:wrist","n":"Forearm bone on the little-finger side (ulna)","re":"Bone_Ulna_{S}$|^{S} ulna$","s":1},
"scaphoid":{"o":"bones","v":"bones:wrist","n":"Scaphoid (a wrist bone)","re":"Scaphoid(Bone)?_{S}$|^{S} scaphoid","s":1},
"carpal":{"o":"bones","v":"bones:hand","n":"Wrist bones (carpals)","re":"(Capitate|Hamate|Lunate|Pisiform|Trapezium|Trapezoid|Triquetr\\w*|Scaphoid)_{S}$","s":1},
"metacarpal":{"o":"bones","v":"bones:hand","n":"Hand bone (metacarpal)","re":"MetacarpalBone_{S}$","s":1},
"finger":{"o":"bones","v":"bones:hand","n":"Finger bone","re":"PhalanxOf\\w*(Finger|Thumb)_{S}$","s":1},
"pelvis":{"o":"bones","v":"bones:hip","n":"Hip bone (pelvis)","re":"HipBone_{S}$|^{S} hip bone","s":1},
"hip_joint":{"o":"bones","v":"bones:hip","n":"Hip joint","re":"Bone_Femur_{S}$|^{S} femur$","s":1},
"femur_neck":{"o":"bones","v":"bones:hip","n":"Neck of the thigh bone (femur)","re":"Bone_Femur_{S}$|^{S} femur$","s":1},
"femur":{"o":"bones","v":"bones:knee","n":"Thigh bone (femur)","re":"Bone_Femur_{S}$|^{S} femur$","s":1},
"patella":{"o":"bones","v":"bones:knee","n":"Kneecap (patella)","re":"Patella_{S}$|^{S} patella$","s":1},
"knee_joint":{"o":"bones","v":"bones:knee","n":"Knee joint","re":"Bone_Femur_{S}$|Bone_Tibia_{S}$","s":1},
"tibia":{"o":"bones","v":"bones:knee","n":"Shin bone (tibia)","re":"Bone_Tibia_{S}$|^{S} tibia$","s":1},
"fibula":{"o":"bones","v":"bones:knee","n":"Thin lower-leg bone (fibula)","re":"Bone_Fibula_{S}$|^{S} fibula$","s":1},
"ankle":{"o":"bones","v":"bones:ankle","n":"Ankle (lower ends of the tibia and fibula)","re":"Bone_Tibia_{S}$|Bone_Fibula_{S}$|Talus_{S}$","s":1},
"talus":{"o":"bones","v":"bones:ankle","n":"Talus (ankle bone)","re":"Talus_{S}$|^{S} talus$","s":1},
"calcaneus":{"o":"bones","v":"bones:foot","n":"Heel bone (calcaneus)","re":"Calcaneus_{S}$|^{S} calcaneus","s":1},
"metatarsal":{"o":"bones","v":"bones:foot","n":"Foot bone (metatarsal)","re":"MetatarsalBone_{S}$","s":1},
"toe":{"o":"bones","v":"bones:foot","n":"Toe bone","re":"PhalanxOf\\w*Toe_{S}$","s":1},
"femoral_vein":{"o":"bones","v":"bones:knee","n":"Thigh vein (femoral vein)","re":"Vessel_FemoralVein_{S}$|^{S} femoral vein$","s":1},
"popliteal_vein":{"o":"bones","v":"bones:knee","n":"Vein behind the knee (popliteal vein)","re":"PoplitealVein_{S}$|^{S} popliteal vein$","s":1},
"tibial_vein":{"o":"bones","v":"bones:knee","n":"Calf veins (tibial veins)","re":"TibialVein_{S}$|^{S} (anterior|posterior) tibial vein$","s":1},
"saphenous_vein":{"o":"bones","v":"bones:knee","n":"Long leg vein under the skin (saphenous vein)","re":"SaphenousVein_{S}$|^{S} (great|small) saphenous vein$","s":1},
"femoral_artery":{"o":"bones","v":"bones:knee","n":"Thigh artery (femoral artery)","re":"Vessel_FemoralArtery_{S}$|^{S} femoral artery$","s":1},
"popliteal_artery":{"o":"bones","v":"bones:knee","n":"Artery behind the knee (popliteal artery)","re":"PoplitealArtery_{S}$|^{S} popliteal artery$","s":1},
"abdominal_aorta":{"o":"bones","v":"bones:hip","n":"Aorta in the belly (abdominal aorta)","re":"Vessel_DescendingAorta$|^Aorta \\(descending\\)$","s":0}
}/*PARTS*/;

/* how each kind of finding looks and reads */
const SPOT_KIND={
 fracture:{p:'Break',c:0xE5484D,w:'Break (fracture)',t:'A break (fracture)'},dislocation:{p:'Out of place',c:0xE5484D,w:'Out of place (dislocation)',t:'A joint out of place (dislocation)'},
 clot:{p:'Clot',c:0x8E1B2E,w:'Blood clot',t:'A blood clot'},infarct:{p:'Damaged area',c:0x8E1B2E,w:'Damaged area (infarct)',t:'An area damaged by a blocked blood supply (infarct)'},fibroid:{p:'Fibroid',c:0xB07A8E,w:'Fibroid',t:'A fibroid, a lump of womb muscle that is not cancer,'},stone:{p:'Stone',c:0xD9A23A,w:'Stone',t:'A stone'},
 mass:{p:'Growth',c:0xB44BB7,w:'Growth (mass)',t:'A growth (mass)'},nodule:{p:'Nodule',c:0xB44BB7,w:'Small lump (nodule)',t:'A small lump (nodule)'},cyst:{p:'Cyst',c:0x4A90D9,w:'Fluid sac (cyst)',t:'A fluid-filled sac (cyst)'},
 narrowing:{p:'Narrowing',c:0xF28C28,w:'Narrowing',t:'A narrowing'},aneurysm:{p:'Bulge',c:0xE5484D,w:'Bulge (aneurysm)',t:'A bulge in the wall (aneurysm)'},
 bleed:{p:'Bleed',c:0xC4291C,w:'Bleeding',t:'Bleeding'},infection:{p:'Infection',c:0xE0B000,w:'Infection',t:'An infection'},inflammation:{p:'Swelling',c:0xF28C28,w:'Swelling (inflammation)',t:'Swelling and irritation (inflammation)'},
 fluid:{p:'Fluid',c:0x4A90D9,w:'Fluid',t:'Extra fluid'},tear:{p:'Tear',c:0xE5484D,w:'Tear',t:'A tear'},degeneration:{p:'Wear',c:0xB07A3A,w:'Wear and tear',t:'Wear and tear'},
 bulge:{p:'Disc bulge',c:0xF28C28,w:'Disc bulge',t:'A bulging disc'},enlargement:{p:'Enlarged',c:0xF28C28,w:'Enlarged',t:'Enlargement'},stent:{p:'Stent',c:0x7D8796,w:'Stent',t:'A stent (a small mesh tube holding it open)'},
 fatty:{p:'Fat',c:0xD9A23A,w:'Fat build-up',t:'Fat build-up'},weak:{p:'Weak pump',c:0xF28C28,w:'Weak pumping',t:'Weaker pumping'},leak:{p:'Leak',c:0xF28C28,w:'Leaky valve',t:'A leaking valve'},
 scar:{p:'Scar',c:0x8C8C8C,w:'Scar',t:'Scarring'},other:{p:'Finding',c:0xF28C28,w:'Finding',t:'Something the doctor noted'}};

const SP={spots:[],marks:[],pins:null,raf:0,focus:null,saved:[]};
/* the heart and the joint models are cached and reused, so every material change is undone when the view closes */
function spSave(m){if(!m.material||m.userData.spSaved)return;const t=m.material;m.userData.spSaved=1;SP.saved.push({m,v:m.visible,o:t.opacity,tr:t.transparent,dw:t.depthWrite,e:t.emissive?t.emissive.getHex():null,ei:t.emissiveIntensity})}
function spRestore(){SP.saved.forEach(x=>{const t=x.m.material;x.m.visible=x.v;delete x.m.userData.spSaved;if(!t)return;t.opacity=x.o;t.transparent=x.tr;t.depthWrite=x.dw;if(x.e!=null&&t.emissive){t.emissive.setHex(x.e);t.emissiveIntensity=x.ei}t.needsUpdate=true});SP.saved=[]}
const spHex=c=>'#'+c.toString(16).padStart(6,'0');
function spAll(){return(DATA&&Array.isArray(DATA.spots))?DATA.spots.filter(s=>SPOT_PARTS[s.part]):[]}
function spView(s){return(SPOT_PARTS[s.part]||{}).v||''}
/* the spots on the view that is open now: an organ, the heart, or one joint of the skeleton */
function spOn(o){const L=spAll();if(o==='heart')return L.filter(s=>spView(s)==='heart');if(o==='bones')return L.filter(s=>spView(s)==='bones:'+O2.bone);return L.filter(s=>spView(s)===o)}
function spName(s){const p=SPOT_PARTS[s.part]||{n:s.part},side=p.s&&s.side?(s.side==='left'?'Left ':s.side==='right'?'Right ':s.side==='both'?'Both sides: ':''):'';return side?side+p.n.charAt(0).toLowerCase()+p.n.slice(1):p.n}
/* the plain sentence. Cancer is named only when the report itself names it without doubt; "suspicious" stays "needs more tests". */
function spPlain(s){const k=SPOT_KIND[s.kind]||SPOT_KIND.other,n=spName(s),where=/^[A-Z][a-z]/.test(n)?n.charAt(0).toLowerCase()+n.slice(1):n,d=s.detail&&!n.includes(s.detail)?' ('+s.detail+')':'';
 let t=`${k.t} in the ${where}${d}.`;if(s.kind==='stent')t=`A stent in the ${where}${d}: a small mesh tube that holds the artery open.`;if(s.kind==='weak')t=`The ${where} is pumping less strongly than usual${d}.`;if(s.kind==='leak')t=`The ${where} is letting some blood leak back${d}.`;if(s.kind==='enlargement')t=`The ${where} is larger than usual${d}.`;if(s.kind==='degeneration')t=`Wear and tear in the ${where}${d}, common with age.`;if(s.kind==='bulge')t=`The ${where} is bulging${d}.`;
 if(s.ca==='confirmed')t+=' The report says this is cancer. Your doctor will explain the stage and the treatment.';
 else if(s.ca==='suspected')t+=' The report asks for more tests to find out exactly what it is. Only those tests can say whether it is cancer.';
 return t}
function spNext(s){if(s.kind==='clot')return'Show this report to a doctor today. If you get sudden breathlessness or chest pain, call 112 now.';if(s.kind==='infarct'&&s.urgent)return'This needs a doctor now. If it is not already being treated, call 112.';if(s.urgent)return'Show this report to a doctor today.';if(s.ca)return'Talk to the specialist your doctor refers you to.';return'Discuss this with your doctor at your next visit.'}

/* ---------- 3D: light the part, put a marker on it ---------- */
function spRe(p,side){if(!p.re)return null;const S=!p.s?'':side==='left'?'Left':side==='right'?'Right':'(Left|Right)';try{return new RegExp(p.re.split('{S}').join(S))}catch(_){return null}}
function spNodes(root,re){const out=[];if(!re)return out;root.traverse(n=>{const dn=n.userData&&n.userData.display_name||'';if((n.name&&re.test(n.name))||(dn&&re.test(dn)))out.push(n)});return out.filter(n=>!out.some(m=>m!==n&&spUnder(n,m)))}
function spUnder(n,m){let q=n.parent;while(q){if(q===m)return true;q=q.parent}return false}
function spMeshes(nodes){const ms=[];nodes.forEach(n=>n.traverse(m=>{if(m.isMesh)ms.push(m)}));return ms}
function spMark(kind,size){const k=SPOT_KIND[kind]||SPOT_KIND.other,col=k.c,g=new THREE.Group();
 const mat=(c,o=1,e=.35)=>new THREE.MeshStandardMaterial({color:c,emissive:c,emissiveIntensity:e,roughness:.45,metalness:0,transparent:o<1,opacity:o,depthTest:false});
 if(kind==='fracture'||kind==='tear'||kind==='dislocation'){/* a jagged crack across the part */const pts=[];for(let i=0;i<=6;i++)pts.push(new THREE.Vector3((i/6-.5)*size*1.6,(i%2?.12:-.12)*size,0));
  const tube=new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts),24,size*.07,6,false),mat(0x3A0A0A,1,.1));g.add(tube)}
 else if(kind==='stone'){const m=new THREE.Mesh(new THREE.DodecahedronGeometry(size*.42,0),mat(col,1,.25));m.scale.set(1,.8,.9);g.add(m)}
 else if(kind==='clot'){/* an elongated plug lying in the vessel */const m=new THREE.Mesh(new THREE.SphereGeometry(size*.26,16,12),mat(col,1,.2));m.scale.set(1,2.2,1);g.add(m)}
 else if(kind==='narrowing'||kind==='stent'){const m=new THREE.Mesh(new THREE.TorusGeometry(size*.38,size*.1,8,24),mat(col,1,.4));g.add(m)}
 else if(kind==='cyst'||kind==='fluid'){g.add(new THREE.Mesh(new THREE.SphereGeometry(size*.42,20,14),mat(col,.55,.2)))}
 else{g.add(new THREE.Mesh(new THREE.SphereGeometry(size*.38,20,14),mat(col,kind==='mass'||kind==='nodule'?1:.8,.3)))}
 /* a soft halo that breathes, so the eye finds it */
 const halo=new THREE.Mesh(new THREE.SphereGeometry(size*.75,20,14),new THREE.MeshBasicMaterial({color:col,transparent:true,opacity:.18,depthTest:false,depthWrite:false}));halo.userData.halo=1;g.add(halo);
 g.traverse(m=>{if(m.isMesh){m.renderOrder=m.userData.halo?18:20;m.raycast=()=>{}}});return g}
function spApply(root,piv,list){spClear3d();if(!root||!list.length)return;root.updateMatrixWorld(true);
 const all=new THREE.Box3();root.traverse(n=>{if(n.isMesh&&n.visible)all.expandByObject(n)});const big=all.isEmpty()?.3:all.getSize(new THREE.Vector3()).length();
 /* the joint models are the right side: a finding on the left side is shown on a mirror image, so "left" is on the left */
 const lefts=list.filter(s=>s.side==='left'&&SPOT_PARTS[s.part].s),rights=list.filter(s=>s.side==='right'&&SPOT_PARTS[s.part].s);
 if(lefts.length&&!rights.length&&lefts.every(s=>{const p=SPOT_PARTS[s.part];return!spNodes(root,spRe(p,'left')).length&&spNodes(root,spRe(p,'right')).length})){piv.scale.x=-Math.abs(piv.scale.x);SP.mirror=piv}
 const others=[];root.traverse(m=>{if(m.isMesh)others.push(m)});const lit=new Set();
 list.forEach((s,i)=>{const p=SPOT_PARTS[s.part];let side=s.side;if(SP.mirror&&side==='left')side='right';let ns=spNodes(root,spRe(p,side));if(!ns.length&&p.s)ns=spNodes(root,spRe(p,''));
  const ms=spMeshes(ns),k=SPOT_KIND[s.kind]||SPOT_KIND.other;ms.forEach(m=>{spSave(m);lit.add(m);m.visible=true;let q=m.parent;while(q&&q!==root){q.visible=true;q=q.parent}if(m.material&&m.material.emissive){m.material.emissive.setHex(k.c);m.material.emissiveIntensity=.28}});
  const b=new THREE.Box3();ms.forEach(m=>b.expandByObject(m));const box=b.isEmpty()?all:b,sz=box.isEmpty()?big*.1:box.getSize(new THREE.Vector3()).length();let c=box.getCenter(new THREE.Vector3());
  /* a curved part (an artery round the heart, a ureter) has its box centre in empty space: put the marker on the part itself, on its
     side facing the viewer, as the model's own labels are placed (organs2 o2Spot) */
  if(ns.length&&typeof o2Spot==='function'&&typeof o2Pos==='function'){try{const at=o2Spot(ns[0],piv);if(at){const q=new THREE.Vector3();o2Pos(at.m,at.i,q);at.m.localToWorld(q);c=q}}catch(_){}}
  const size=Math.max(big*.035,Math.min(big*.14,sz*.32));const mk=spMark(s.kind,size);piv.updateMatrixWorld(true);const lc=piv.worldToLocal(c.clone());mk.position.copy(lc);
  if(SP.mirror)mk.scale.x=-1;piv.add(mk);SP.marks.push({mk,s,i,wc:c,size})});
 /* everything else steps back a little so the lit part reads */
 if(lit.size)others.forEach(m=>{if(lit.has(m)||!m.material)return;spSave(m);m.material.transparent=true;m.material.opacity=Math.min(m.material.opacity??1,.5);m.material.depthWrite=false});
 spPins();if(!SP.raf)SP.raf=requestAnimationFrame(spTick)}
function spClear3d(){spRestore();SP.marks.forEach(x=>x.mk.parent&&x.mk.parent.remove(x.mk));SP.marks=[];if(SP.mirror){SP.mirror.scale.x=Math.abs(SP.mirror.scale.x);SP.mirror=null}const el=$('#sppins');if(el)el.remove()}
function spOff(){spClear3d();if(SP.raf){cancelAnimationFrame(SP.raf);SP.raf=0}SP.focus=null}
/* numbered pins that follow the markers */
function spPins(){let el=$('#sppins');if(!el){el=document.createElement('div');el.id='sppins';document.body.appendChild(el)}
 el.innerHTML=SP.marks.map((x,j)=>{const k=SPOT_KIND[x.s.kind]||SPOT_KIND.other;return`<button class="sppin" data-j="${j}" style="--c:${spHex(k.c)}" data-onclick="spCard(${j})" aria-label="${esc(spName(x.s))}"><b>${j+1}</b>${esc(k.p||k.w)}${x.s.size&&/%/.test(x.s.size)?' '+esc(x.s.size):''}</button>`}).join('')}
function spTick(t){SP.raf=0;if(!SP.marks.length)return;const el=$('#sppins'),r=$('#gl').getBoundingClientRect(),v=new THREE.Vector3(),k=1+.12*Math.sin(t/260);
 const cd=$('#card'),cr=cd&&cd.classList.contains('on')?cd.getBoundingClientRect():null,under=(x,y)=>cr&&x>cr.left-8&&x<cr.right+8&&y>cr.top-10&&y<cr.bottom;
 const L=[];SP.marks.forEach((x,j)=>{x.mk.children.forEach(c=>{if(c.userData.halo)c.scale.setScalar(U.still?1:k)});x.mk.getWorldPosition(v);v.project(cam);const b=el&&el.children[j];if(!b)return;
  const px=r.left+(v.x+1)/2*r.width,py=r.top+(1-v.y)/2*r.height,w=b.offsetWidth||90;let x0=px+10;if(under(x0+w,py-16)||x0+w>innerWidth-6)x0=px-10-w;L.push({b,x:x0,y:py-30,w,ok:v.z<1})});
 /* two findings close together: the second label steps down instead of covering the first */
 L.sort((a,b)=>a.y-b.y);for(let i=0;i<L.length;i++)for(let j=0;j<i;j++){const a=L[j],c=L[i];if(Math.abs(c.x-a.x)<(a.w+c.w)/2+4&&c.y-a.y<30)c.y=a.y+30}
 L.forEach(l=>{l.b.style.transform=`translate(${Math.round(l.x)}px,${Math.round(l.y)}px)`;l.b.style.opacity=l.ok&&!under(l.x,l.y+14)&&!under(l.x+l.w,l.y+14)?1:0});
 SP.raf=requestAnimationFrame(spTick)}

/* ---------- the card ---------- */
function spRow(s,j){const k=SPOT_KIND[s.kind]||SPOT_KIND.other;return`<div class="spc" data-onclick="spFocus(${j})">
 <div class="row" style="gap:10px;align-items:flex-start"><span class="spn" style="background:${spHex(k.c)}">${j+1}</span><div style="flex:1;min-width:0">
 <div class="spk" style="color:${spHex(k.c)}">${esc(k.w.toUpperCase())}${s.size?' · '+esc(s.size):''}</div><div class="spt">${esc(spName(s))}</div>
 <p class="spp">${esc(spPlain(s))}</p>${s.words?`<p class="spq"><span>Your report says</span>“${esc(s.words)}”</p>`:''}
 <div class="spm">${esc([s.rep,s.date?fmtD(s.date):''].filter(Boolean).join(' · '))}</div>
 <div class="spx ${s.urgent?'u':''}">${esc(spNext(s))}</div></div></div></div>`}
function spBlock(list,head){if(!list.length)return'';return`<div class="spb"><div class="sph">${esc(head||'FROM YOUR SCAN REPORT')}</div>${list.map(spRow).join('')}
 <p class="spd">This shows where the report says the finding is, on a standard body. It is not read from your scan images, and the size and place are approximate. Your doctor will explain what it means for you.</p></div>`}
function spCard(j){const c=$('#card');if(!c)return;const el=c.querySelectorAll('.spc')[j];if(el){el.scrollIntoView({behavior:'smooth',block:'nearest'});el.classList.add('on');setTimeout(()=>el.classList.remove('on'),1400)}spFocus(j)}
function spFocus(j){const x=SP.marks[j];if(!x)return;SP.focus=j;const v=new THREE.Vector3();x.mk.getWorldPosition(v);
 /* bring the marker to the middle of the free space above the card */
 goalY=v.y-goalZ*.08}
/* put the spot block into the organ card that body.html has just drawn */
function spIntoCard(list,o){const c=$('#card');if(!c||!list.length)return;const ovx=c.querySelector('.ovx');const html=spBlock(list);
 if(ovx){const lab=ovx.querySelectorAll('.ovb,.ovk,.ovr0,.fx').length;const t=ovx.querySelector('.ovt');
  if(t&&/^No results yet|^No .* yet/i.test(t.textContent)){t.textContent=list.length===1?'1 finding on your scan report':list.length+' findings on your scan report';const cd=ovx.querySelector('p.cd');if(cd)cd.remove();const ov=ovx.querySelector('.ove');if(ov)ov.style.color=spHex((SPOT_KIND[list[0].kind]||SPOT_KIND.other).c)}
  const at=t||ovx.firstElementChild;at.insertAdjacentHTML('afterend',html);return}
 c.insertAdjacentHTML('beforeend',html)}

/* ---------- where it hooks in ---------- */
const _spVOrgan=vOrgan;vOrgan=async function(o){spOff();await _spVOrgan(o);if(!OG||!VIEW||VIEW.o!==o)return;const L=spOn(o);if(!L.length){spOther(o);return}
 spApply(OG.root,OG.piv,L);spIntoCard(L,o);if(VIEW.spot!=null){const j=L.findIndex(s=>s.rid+':'+s.i===VIEW.spot);if(j>=0)setTimeout(()=>spCard(j),500)}};
/* a joint with nothing on it, while the report is about another one: offer that one */
function spOther(o){if(o!=='bones')return;const L=spAll().filter(s=>spView(s).startsWith('bones:'));if(!L.length)return;const c=$('#card');if(!c)return;
 const by=[...new Set(L.map(spView))];c.insertAdjacentHTML('beforeend',`<div class="spb"><div class="sph">FROM YOUR SCAN REPORT</div><div class="row" style="flex-wrap:wrap;gap:6px">${by.map(v=>{const s=L.find(x=>spView(x)===v);return`<button class="chip" data-onclick="spGo('${esc(s.rid)}:${s.i}')">${esc(spName(s))}</button>`}).join('')}</div></div>`)}
if(typeof h3Show==='function'){const _h3S=h3Show;h3Show=async function(kind){await _h3S(kind);if(!H3||!H3.root)return;const L=spOn('heart');if(L.length){spApply(H3.root,H3.piv,L)}}}
if(typeof h3Sheet==='function'){const _h3Sh=h3Sheet;h3Sheet=function(){_h3Sh();const L=spOn('heart');if(!L.length)return;const c=$('#card'),eb=c&&c.querySelector('.eb');if(eb)eb.insertAdjacentHTML('afterend',spBlock(L));else if(c)c.insertAdjacentHTML('beforeend',spBlock(L))}}
if(typeof h3Off==='function'){const _h3O=h3Off;h3Off=function(){spOff();_h3O()}}
{const _ogO=ogOff;ogOff=function(){spOff();_ogO()}}
/* a report: its spots, each opening its own part */
{const _vR=vReport;vReport=function(rid){_vR(rid);const L=spAll().filter(s=>s.rid===rid);if(!L.length)return;const c=$('#card');if(!c)return;
 const only=!(DATA.findings||[]).some(f=>f.rid===rid);xbody([...new Set(L.map(s=>SPOT_PARTS[s.part].o))].filter(o=>typeof onBody!=='function'||onBody(o)));
 const rows=L.map(s=>{const k=SPOT_KIND[s.kind]||SPOT_KIND.other;return vRow(spHex(k.c),esc(k.w+' · '+spName(s)),esc(s.words||''),`spGo('${esc(s.rid)}:${s.i}')`)}).join('');
 const html=`<div class="spb"><div class="sph">WHERE THE REPORT POINTS</div><div class="mlist">${rows}</div><p class="spd">Tap one to see the exact part.</p></div>`;
 if(only)sheet(`<div class="ovx"><div class="ove">${esc((L[0].rep||'Report').toUpperCase())}</div><div class="ovt">${L.length===1?'1 finding':L.length+' findings'} on the body</div></div>${html}`);else c.insertAdjacentHTML('beforeend',html)}}
/* open the exact part for one spot: "rid:index" */
function spGo(key){const s=spAll().find(x=>x.rid+':'+x.i===key);if(!s)return;const v=spView(s);
 if(v==='heart'){vgo({k:'heart'},'Report');return}if(v.startsWith('bones:')){O2.bone=v.slice(6);O2.boneUser=true}/* organs2 would otherwise pick the joint from lab results */vgo({k:'organ',o:v.startsWith('bones:')?'bones':v,spot:key},'Report')}
window.spGo=spGo;
(()=>{const st=document.createElement('style');st.textContent=`
#sppins{position:fixed;inset:0;pointer-events:none;z-index:6}
.sppin{position:absolute;left:0;top:0;pointer-events:auto;height:26px;border-radius:13px;border:2px solid #fff;background:var(--c);color:#fff;font:700 12.5px/22px var(--uh-f,system-ui);white-space:nowrap;box-shadow:0 2px 10px rgba(0,0,0,.45);transition:opacity .2s;padding:0 9px 0 4px;display:flex;align-items:center;gap:5px}
.sppin b{display:inline-flex;width:18px;height:18px;border-radius:9px;background:#fff;color:var(--c);font-size:11.5px;align-items:center;justify-content:center}
.spb{margin:12px 0 4px}.sph{font-size:12px;font-weight:700;letter-spacing:.06em;color:var(--ink3,#5B6474);margin:0 2px 8px}
.spc{border:1px solid rgba(143,160,190,.22);border-radius:16px;padding:12px;margin-bottom:10px;background:rgba(127,140,165,.10);color:var(--ink);cursor:pointer;transition:box-shadow .3s}.spc.on{box-shadow:0 0 0 3px rgba(29,91,216,.35)}
.spn{flex:none;width:24px;height:24px;border-radius:12px;color:#fff;font-weight:700;font-size:13px;display:flex;align-items:center;justify-content:center;margin-top:2px}
.spk{font-size:11.5px;font-weight:700;letter-spacing:.05em}.spt{font-size:17px;font-weight:700;margin-top:1px}
.spp{margin:6px 0 0;font-size:15px;line-height:1.45;color:var(--ink,#0B1220)}.spq{margin:8px 0 0;font-size:14px;line-height:1.4;color:var(--ink2,#3A4252);font-style:italic}
.spq span{display:block;font-style:normal;font-size:11.5px;font-weight:700;letter-spacing:.04em;color:var(--ink3,#5B6474);text-transform:uppercase;margin-bottom:2px}
.spm{font-size:12.5px;color:var(--ink3,#5B6474);margin-top:6px}.spx{margin-top:8px;font-size:13.5px;font-weight:600;color:#1D5BD8}.spx.u{color:#C4291C}
.spd{font-size:12px;color:var(--ink3,#5B6474);margin:4px 2px 0;line-height:1.4}`;document.head.appendChild(st)})();
